//! Uma conta presa no banco não atrasa as outras, e os comandos que esperavam por ela nunca
//! deixam o disponível negativo (regra 2). Sobe PostgreSQL e NATS com Testcontainers e o serviço
//! no próprio processo do teste.

use std::{collections::HashSet, time::Duration};

use async_nats::jetstream;
use pay_ledger_ms::proto::{
    ExecuteRequest, ExecuteResponse, Outcome, Reserve, execute_request::Command,
    ledger_service_client::LedgerServiceClient,
};
use serde_json::Value;
use sqlx::{
    Connection, PgConnection, PgPool,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use testcontainers::{
    ContainerAsync, GenericImage, ImageExt,
    core::{IntoContainerPort, WaitFor},
    runners::AsyncRunner,
};
use testcontainers_modules::postgres::Postgres;
use tokio::{
    net::TcpListener,
    sync::mpsc,
    time::{sleep, timeout},
};
use tonic::transport::Channel;
use tonic_health::pb::{
    HealthCheckRequest, health_check_response::ServingStatus, health_client::HealthClient,
};

const SERVICE: &str = "ledger.v1.LedgerService";
const TRACEPARENT: &str = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";
// Folga para subir o serviço e migrar numa máquina dividida.
const WAIT: Duration = Duration::from_secs(30);
// Conta livre responde em milissegundos; 2 s fica bem abaixo dos 5 s em que o banco solta um
// comando preso, então só passa quem não espera a conta presa.
const FREE: Duration = Duration::from_secs(2);
// Separa as sessões do teste das do serviço em pg_stat_activity.
const TEST_APP: &str = "hidden-test";
const NO_DOCKER: &str = "Testcontainers não alcançou o Docker: suba o dockerd";
// Mesmas imagens, com digest, de tests/ledger.rs.
const PG_TAG: &str = "18.7@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328";
const NATS_TAG: &str =
    "2.11.17-alpine@sha256:e4bf19f15fd3218814a4e3c9e0064e1334bd8aa20d5984b9f1a0afd084f8cc00";

struct Svc {
    client: LedgerServiceClient<Channel>,
    db: PgPool,
    _pg: ContainerAsync<Postgres>,
    _nats: ContainerAsync<GenericImage>,
}

async fn start() -> Svc {
    let pg = Postgres::default()
        .with_host_auth()
        .with_tag(PG_TAG)
        .start()
        .await
        .expect(NO_DOCKER);
    let host = format!(
        "{}:{}",
        pg.get_host().await.unwrap(),
        pg.get_host_port_ipv4(5432).await.unwrap()
    );
    let mut admin = PgConnection::connect(&format!("postgres://postgres@{host}/postgres"))
        .await
        .unwrap();
    sqlx::raw_sql(include_str!("roles.sql"))
        .execute(&mut admin)
        .await
        .unwrap();
    let db: PgConnectOptions = format!("postgres://pay_ledger@{host}/postgres")
        .parse()
        .unwrap();
    let nats = GenericImage::new("nats", NATS_TAG)
        .with_exposed_port(4222.tcp())
        .with_wait_for(WaitFor::message_on_stderr("Server is ready"))
        .with_cmd(["-js"])
        .start()
        .await
        .expect(NO_DOCKER);
    let nats_url = format!(
        "nats://{}:{}",
        nats.get_host().await.unwrap(),
        nats.get_host_port_ipv4(4222).await.unwrap()
    );
    let js = jetstream::new(async_nats::connect(&nats_url).await.unwrap());
    let mut stream = serde_json::to_value(jetstream::stream::Config::default()).unwrap();
    let contract: Value =
        serde_json::from_str(include_str!("../contract/events/stream.json")).unwrap();
    for (key, value) in contract.as_object().unwrap() {
        stream[key] = value.clone();
    }
    js.get_or_create_stream(serde_json::from_value::<jetstream::stream::Config>(stream).unwrap())
        .await
        .unwrap();

    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(pay_ledger_ms::run(
        listener,
        db.clone(),
        nats_url,
        std::future::pending(),
    ));
    let channel = Channel::from_shared(format!("http://{addr}"))
        .unwrap()
        .connect()
        .await
        .unwrap();
    timeout(WAIT, async {
        loop {
            let status = HealthClient::new(channel.clone())
                .check(HealthCheckRequest {
                    service: SERVICE.into(),
                })
                .await
                .map(|r| r.into_inner().status)
                .unwrap_or_default();
            if status == ServingStatus::Serving as i32 {
                return;
            }
            sleep(Duration::from_millis(100)).await;
        }
    })
    .await
    .expect("serviço não ficou pronto");
    Svc {
        client: LedgerServiceClient::new(channel),
        db: PgPoolOptions::new()
            .connect_with(db.application_name(TEST_APP))
            .await
            .unwrap(),
        _pg: pg,
        _nats: nats,
    }
}

fn uid(prefix: &str) -> String {
    format!("{prefix}-{}", uuid::Uuid::new_v4().simple())
}

fn reserve(account: &str, cents: i64) -> ExecuteRequest {
    let payment = uid("pay");
    ExecuteRequest {
        command_id: format!("{payment}:reserve"),
        payment_id: payment,
        traceparent: TRACEPARENT.into(),
        command: Some(Command::Reserve(Reserve {
            account_id: account.into(),
            amount_cents: cents,
        })),
    }
}

fn outcome(r: &ExecuteResponse) -> Outcome {
    Outcome::try_from(r.outcome).unwrap()
}

/// Abre a conta com saldo inicial, lançado contra a conta interna de abertura (soma zero).
async fn open_account(db: &PgPool, cents: i64) -> String {
    let id = uid("acc");
    sqlx::query("INSERT INTO account (id, posted_cents, version) VALUES ($1, $2, 1)")
        .bind(&id)
        .bind(cents)
        .execute(db)
        .await
        .unwrap();
    sqlx::query(
        "INSERT INTO entry (transaction_id, account_id, amount_cents)
         VALUES ('open:' || $1, $1, $2), ('open:' || $1, 'internal:opening', -$2)",
    )
    .bind(&id)
    .bind(cents)
    .execute(db)
    .await
    .unwrap();
    id
}

/// Regras 1 a 3 no banco inteiro.
async fn assert_books(db: &PgPool) {
    let checks: [(&str, &str); 3] = [
        (
            "SELECT count(*) FROM (SELECT transaction_id FROM entry
             GROUP BY transaction_id HAVING sum(amount_cents) <> 0) t",
            "transação que não soma zero",
        ),
        (
            "SELECT count(*) FROM account a WHERE posted_cents <>
             (SELECT coalesce(sum(amount_cents), 0) FROM entry e WHERE e.account_id = a.id)",
            "saldo lançado difere da soma dos lançamentos",
        ),
        (
            "SELECT count(*) FROM account a WHERE posted_cents - reserved_cents < 0 OR reserved_cents <>
             (SELECT coalesce(sum(amount_cents), 0) FROM reservation r
              WHERE r.account_id = a.id AND r.state = 'OPEN')",
            "disponível negativo ou diferente de lançado menos reservas abertas",
        ),
    ];
    for (sql, message) in checks {
        let n: i64 = sqlx::query_scalar(sql).fetch_one(db).await.unwrap();
        assert_eq!(n, 0, "{message}");
    }
}

#[tokio::test]
async fn held_account_waits_alone_and_never_overspends() {
    let svc = start().await;
    let held = open_account(&svc.db, 1_000).await;
    let mut free = Vec::new();
    for _ in 0..8 {
        free.push(open_account(&svc.db, 1_000).await);
    }

    // Outra sessão segura a linha da conta movimentada.
    let mut holder = svc.db.begin().await.unwrap();
    sqlx::query("SELECT 1 FROM account WHERE id = $1 FOR UPDATE")
        .bind(&held)
        .execute(&mut *holder)
        .await
        .unwrap();

    // Dois streams, cada um com 12 reservas de 100 na conta presa (saldo para 10 no total) e,
    // depois delas, 4 reservas em contas livres. 32 comandos: cabem no pool do serviço.
    let (tx, mut rx) = mpsc::unbounded_channel::<ExecuteResponse>();
    let mut free_ids = HashSet::new();
    let mut held_ids = HashSet::new();
    for accounts in free.chunks(4) {
        let mut reqs: Vec<ExecuteRequest> = (0..12).map(|_| reserve(&held, 100)).collect();
        held_ids.extend(reqs.iter().map(|r| r.command_id.clone()));
        let tail: Vec<ExecuteRequest> = accounts.iter().map(|a| reserve(a, 100)).collect();
        free_ids.extend(tail.iter().map(|r| r.command_id.clone()));
        reqs.extend(tail);
        let mut client = svc.client.clone();
        let tx = tx.clone();
        tokio::spawn(async move {
            let mut out = client
                .execute(tokio_stream::iter(reqs))
                .await
                .unwrap()
                .into_inner();
            while let Some(r) = out.message().await.unwrap() {
                tx.send(r).unwrap();
            }
        });
    }
    drop(tx);

    // As contas livres respondem enquanto a outra está presa.
    let mut answered = Vec::new();
    timeout(FREE, async {
        while !free_ids.iter().all(|id| {
            answered
                .iter()
                .any(|r: &ExecuteResponse| &r.command_id == id)
        }) {
            answered.push(rx.recv().await.expect("stream fechou antes da resposta"));
        }
    })
    .await
    .expect("conta livre esperou a conta presa");
    for r in &answered {
        assert!(
            free_ids.contains(&r.command_id),
            "conta presa respondeu antes de soltar"
        );
        assert_eq!(outcome(r), Outcome::Applied);
    }

    // Os 24 comandos da conta presa chegaram ao banco antes de ela soltar.
    let waiting = "SELECT count(*) FROM pg_stat_activity
                   WHERE wait_event_type = 'Lock' AND application_name <> $1";
    timeout(FREE, async {
        loop {
            let n: i64 = sqlx::query_scalar(waiting)
                .bind(TEST_APP)
                .fetch_one(&svc.db)
                .await
                .unwrap();
            if n >= 24 {
                return;
            }
            sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .expect("comandos da conta presa não chegaram ao banco");
    assert!(
        rx.try_recv().is_err(),
        "conta presa respondeu antes de soltar"
    );

    holder.rollback().await.unwrap();
    let mut held_answers = Vec::new();
    timeout(WAIT, async {
        while held_answers.len() < 24 {
            held_answers.push(rx.recv().await.expect("stream fechou antes da resposta"));
        }
    })
    .await
    .expect("conta presa não andou depois de soltar");
    assert!(
        held_answers
            .iter()
            .all(|r| held_ids.contains(&r.command_id))
    );
    let applied = held_answers
        .iter()
        .filter(|r| outcome(r) == Outcome::Applied)
        .count();
    let refused = held_answers
        .iter()
        .filter(|r| outcome(r) == Outcome::InsufficientFunds)
        .count();
    assert_eq!(
        (applied, refused),
        (10, 14),
        "saldo de 1000 só cobre 10 de 100"
    );

    // Disponível exato em centavos: zero na conta presa, 900 em cada livre.
    let available = "SELECT posted_cents - reserved_cents FROM account WHERE id = $1";
    let held_available: i64 = sqlx::query_scalar(available)
        .bind(&held)
        .fetch_one(&svc.db)
        .await
        .unwrap();
    assert_eq!(held_available, 0);
    for account in &free {
        let n: i64 = sqlx::query_scalar(available)
            .bind(account)
            .fetch_one(&svc.db)
            .await
            .unwrap();
        assert_eq!(n, 900);
    }
    let open: i64 = sqlx::query_scalar(
        "SELECT coalesce(sum(amount_cents), 0)::bigint FROM reservation
         WHERE account_id = $1 AND state = 'OPEN'",
    )
    .bind(&held)
    .fetch_one(&svc.db)
    .await
    .unwrap();
    assert_eq!(open, 1_000);
    assert_books(&svc.db).await;
}
