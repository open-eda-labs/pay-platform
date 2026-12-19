//! Queda do pay-ledger-ms no meio de um comando e reinício: o mesmo comando, reenviado, tem um
//! efeito só, e o disponível fica exato em centavos (regra 4: toda reserva termina uma vez).
//! Sobe PostgreSQL e NATS com Testcontainers e o binário do serviço como processo de verdade.

use std::{
    process::{Child, Command as Process, Stdio},
    time::Duration,
};

use async_nats::jetstream;
use pay_ledger_ms::proto::{
    ExecuteRequest, ExecuteResponse, Outcome, Reserve, Settle, execute_request::Command,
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
use tokio::time::{sleep, timeout};
use tonic::transport::Channel;
use tonic_health::pb::{
    HealthCheckRequest, health_check_response::ServingStatus, health_client::HealthClient,
};

const SERVICE: &str = "ledger.v1.LedgerService";
const TRACEPARENT: &str = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";
// Folga para subir o processo, migrar e chegar à gravação numa máquina dividida.
const WAIT: Duration = Duration::from_secs(30);
// Separa as sessões do teste das do serviço em pg_stat_activity.
const TEST_APP: &str = "hidden-test";
const NO_DOCKER: &str = "Testcontainers não alcançou o Docker: suba o dockerd";
// Mesmas imagens, com digest, de tests/ledger.rs.
const PG_TAG: &str = "18.7@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328";
const NATS_TAG: &str =
    "2.11.17-alpine@sha256:e4bf19f15fd3218814a4e3c9e0064e1334bd8aa20d5984b9f1a0afd084f8cc00";

struct Infra {
    db_url: String,
    db: PgPool,
    nats_url: String,
    _pg: ContainerAsync<Postgres>,
    _nats: ContainerAsync<GenericImage>,
}

async fn infra() -> Infra {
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
    let db_url = format!("postgres://pay_ledger@{host}/postgres");
    let options: PgConnectOptions = db_url.parse().unwrap();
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
    Infra {
        db_url,
        db: PgPoolOptions::new()
            .connect_with(options.application_name(TEST_APP))
            .await
            .unwrap(),
        nats_url,
        _pg: pg,
        _nats: nats,
    }
}

/// O binário do serviço. Cair é SIGKILL: nenhum código de encerramento roda.
struct Ledger {
    child: Child,
    client: LedgerServiceClient<Channel>,
}

impl Drop for Ledger {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

async fn start(infra: &Infra) -> Ledger {
    let port = std::net::TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port();
    let child = Process::new(env!("CARGO_BIN_EXE_pay-ledger-ms"))
        .env("DATABASE_URL", &infra.db_url)
        .env("NATS_URL", &infra.nats_url)
        .env("GRPC_ADDR", format!("127.0.0.1:{port}"))
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let mut ledger = Ledger {
        child,
        client: LedgerServiceClient::new(Channel::from_static("http://127.0.0.1:1").connect_lazy()),
    };
    let channel = timeout(WAIT, async {
        loop {
            if let Ok(channel) = Channel::from_shared(format!("http://127.0.0.1:{port}"))
                .unwrap()
                .connect()
                .await
            {
                let status = HealthClient::new(channel.clone())
                    .check(HealthCheckRequest {
                        service: SERVICE.into(),
                    })
                    .await
                    .map(|r| r.into_inner().status)
                    .unwrap_or_default();
                if status == ServingStatus::Serving as i32 {
                    return channel;
                }
            }
            sleep(Duration::from_millis(100)).await;
        }
    })
    .await
    .expect("serviço não ficou pronto");
    ledger.client = LedgerServiceClient::new(channel);
    ledger
}

fn uid(prefix: &str) -> String {
    format!("{prefix}-{}", uuid::Uuid::new_v4().simple())
}

fn reserve(payment: &str, account: &str, cents: i64) -> ExecuteRequest {
    ExecuteRequest {
        command_id: format!("{payment}:reserve"),
        payment_id: payment.into(),
        traceparent: TRACEPARENT.into(),
        command: Some(Command::Reserve(Reserve {
            account_id: account.into(),
            amount_cents: cents,
        })),
    }
}

fn settle(payment: &str) -> ExecuteRequest {
    ExecuteRequest {
        command_id: format!("{payment}:settle"),
        payment_id: payment.into(),
        traceparent: TRACEPARENT.into(),
        command: Some(Command::Settle(Settle {})),
    }
}

async fn exec_one(
    client: &mut LedgerServiceClient<Channel>,
    req: ExecuteRequest,
) -> ExecuteResponse {
    client
        .execute(tokio_stream::iter([req]))
        .await
        .unwrap()
        .into_inner()
        .message()
        .await
        .unwrap()
        .expect("stream fechou antes da resposta")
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

async fn count(db: &PgPool, sql: &'static str, arg: &str) -> i64 {
    sqlx::query_scalar(sql)
        .bind(arg)
        .fetch_one(db)
        .await
        .unwrap()
}

/// (lançado, disponível)
async fn balance(db: &PgPool, account: &str) -> (i64, i64) {
    sqlx::query_as("SELECT posted_cents, posted_cents - reserved_cents FROM account WHERE id = $1")
        .bind(account)
        .fetch_one(db)
        .await
        .unwrap()
}

/// Regras 1 a 4 no banco inteiro, e um efeito por chave de comando.
async fn assert_books(db: &PgPool) {
    let checks: [(&str, &str); 5] = [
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
            "disponível difere de lançado menos reservas abertas",
        ),
        (
            "SELECT abs((SELECT count(*) FROM reservation)
                      - (SELECT count(*) FROM command WHERE kind = 'reserve' AND outcome = 1))",
            "reservas gravadas diferem das chaves de reserva aplicadas",
        ),
        (
            "SELECT abs((SELECT count(DISTINCT transaction_id) FROM entry
                         WHERE transaction_id NOT LIKE 'open:%')
                      - (SELECT count(*) FROM command WHERE kind = 'settle' AND outcome = 1))",
            "efetivações gravadas diferem das chaves de efetivação aplicadas",
        ),
    ];
    for (sql, message) in checks {
        let n: i64 = sqlx::query_scalar(sql).fetch_one(db).await.unwrap();
        assert_eq!(n, 0, "{message}");
    }
}

/// Trava a tabela, manda o comando e derruba o processo quando a sessão dele para na gravação
/// que casa com `write`. As sessões do processo morto também caem antes de a trava sair.
async fn crash_at(
    db: &PgPool,
    ledger: Ledger,
    table: &'static str,
    write: &str,
    req: ExecuteRequest,
) {
    let mut locker = db.begin().await.unwrap();
    // Nome de tabela fixo, escolhido no próprio teste.
    sqlx::query(sqlx::AssertSqlSafe(format!(
        "LOCK TABLE {table} IN EXCLUSIVE MODE"
    )))
    .execute(&mut *locker)
    .await
    .unwrap();
    let mut client = ledger.client.clone();
    let call = tokio::spawn(async move {
        if let Ok(response) = client.execute(tokio_stream::iter([req])).await {
            let _ = response.into_inner().message().await;
        }
    });
    let waiting = "SELECT count(*) FROM pg_stat_activity
                   WHERE wait_event_type = 'Lock' AND query ~* $1 AND application_name <> $2";
    timeout(WAIT, async {
        loop {
            let n: i64 = sqlx::query_scalar(waiting)
                .bind(write)
                .bind(TEST_APP)
                .fetch_one(db)
                .await
                .unwrap();
            if n > 0 {
                return;
            }
            sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .unwrap_or_else(|_| panic!("comando não chegou à gravação em {table}"));
    drop(ledger);
    sqlx::query(
        "SELECT pg_terminate_backend(pid, 10000) FROM pg_stat_activity
         WHERE usename = current_user AND application_name <> $1 AND pid <> pg_backend_pid()",
    )
    .bind(TEST_APP)
    .execute(db)
    .await
    .unwrap();
    locker.rollback().await.unwrap();
    let _ = call.await;
}

#[tokio::test]
async fn command_resent_after_crash_mid_write_has_one_effect() {
    let infra = infra().await;
    let db = &infra.db;
    let mut ledger = start(&infra).await;

    // Comando confirmado antes de tudo: depois do reinício, o reenvio devolve o mesmo resultado.
    let done_account = open_account(db, 1_000).await;
    let done = uid("pay");
    let r = exec_one(&mut ledger.client, reserve(&done, &done_account, 300)).await;
    assert_eq!((outcome(&r), r.duplicate), (Outcome::Applied, false));

    // Uma queda em cada gravação de cada comando, com reinício depois de cada uma.
    let mut reserves = Vec::new();
    for (table, write) in [
        (
            "command",
            r"^\s*(insert\s+into|update)\s+(ledger\.)?command\y",
        ),
        (
            "reservation",
            r"^\s*insert\s+into\s+(ledger\.)?reservation\y",
        ),
        ("outbox", r"^\s*insert\s+into\s+(ledger\.)?outbox\y"),
    ] {
        let account = open_account(db, 1_000).await;
        let payment = uid("pay");
        crash_at(db, ledger, table, write, reserve(&payment, &account, 300)).await;
        ledger = start(&infra).await;
        reserves.push((payment, account));
    }
    let mut settles = Vec::new();
    for (table, write) in [
        (
            "command",
            r"^\s*(insert\s+into|update)\s+(ledger\.)?command\y",
        ),
        ("entry", r"^\s*insert\s+into\s+(ledger\.)?entry\y"),
    ] {
        let account = open_account(db, 1_000).await;
        let payment = uid("pay");
        let r = exec_one(&mut ledger.client, reserve(&payment, &account, 300)).await;
        assert_eq!(outcome(&r), Outcome::Applied);
        crash_at(db, ledger, table, write, settle(&payment)).await;
        ledger = start(&infra).await;
        settles.push((payment, account));
    }

    // Reenvio de tudo, duas vezes: a primeira aplica ou devolve o guardado; a segunda é repetição.
    let r = exec_one(&mut ledger.client, reserve(&done, &done_account, 300)).await;
    assert_eq!((outcome(&r), r.duplicate), (Outcome::Applied, true));
    for (payment, account) in &reserves {
        for duplicate in [None, Some(true)] {
            let r = exec_one(&mut ledger.client, reserve(payment, account, 300)).await;
            assert_eq!(
                outcome(&r),
                Outcome::Applied,
                "reserva reenviada depois da queda"
            );
            if let Some(duplicate) = duplicate {
                assert_eq!(r.duplicate, duplicate);
            }
        }
    }
    for (payment, _) in &settles {
        for duplicate in [None, Some(true)] {
            let r = exec_one(&mut ledger.client, settle(payment)).await;
            assert_eq!(
                outcome(&r),
                Outcome::Applied,
                "efetivação reenviada depois da queda"
            );
            if let Some(duplicate) = duplicate {
                assert_eq!(r.duplicate, duplicate);
            }
        }
    }

    // Um efeito por chave e o disponível exato em centavos.
    let commands = "SELECT count(*) FROM command WHERE payment_id = $1";
    let reservations = "SELECT count(*) FROM reservation WHERE payment_id = $1";
    let events = "SELECT count(*) FROM outbox WHERE payload->>'account_id' = $1";
    let open = "SELECT count(*) FROM reservation WHERE payment_id = $1 AND state = 'OPEN'";
    let settled = "SELECT count(*) FROM reservation WHERE payment_id = $1 AND state = 'SETTLED'";
    let entries = "SELECT count(*) FROM entry WHERE transaction_id = $1 || ':settle'";
    for (payment, account) in reserves
        .iter()
        .chain([(done.clone(), done_account.clone())].iter())
    {
        assert_eq!(count(db, commands, payment).await, 1);
        assert_eq!(count(db, open, payment).await, 1);
        assert_eq!(count(db, reservations, payment).await, 1);
        assert_eq!(count(db, events, account).await, 1);
        assert_eq!(balance(db, account).await, (1_000, 700));
    }
    for (payment, account) in &settles {
        assert_eq!(count(db, commands, payment).await, 2);
        assert_eq!(count(db, settled, payment).await, 1);
        assert_eq!(count(db, entries, payment).await, 2);
        assert_eq!(count(db, events, account).await, 2);
        assert_eq!(balance(db, account).await, (700, 700));
    }
    assert_books(db).await;
}
