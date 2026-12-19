# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==9.2.0", "psycopg[binary]==3.3.10"]
# ///
"""Queda de cada serviço no meio de 10 mil pagamentos (plano-nuvem.md, onda 2, tarefa 5).

Roda contra o compose já de pé (comandos no README). Dispara CHAOS_N pagamentos (padrão 10 mil)
espalhados por LOAD_S segundos e, no meio, derruba com SIGKILL e religa um serviço por vez. No fim,
espera tudo assentar, confere o estado final de cada pagamento pelo final do valor (cartões do
pay-spi-sim), o saldo de cada conta e roda o pay-recon-job: as seis regras com zero diferença.

Carga: threads da biblioteca padrão com urllib, como o test_flow.py. O k6 do plano entra com o
perfil completo no cluster; aqui basta uma taxa fixa, sem dependência nova.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "http://127.0.0.1:8080"
DB = "postgres://postgres@127.0.0.1:5432/postgres"  # superusuário pela autenticação trust
N = int(os.environ.get("CHAOS_N", "10000"))  # 1 mil para calibrar
LOAD_S = 300  # a carga dura o mesmo com 1 mil ou 10 mil: as quedas caem sempre no meio
ACCOUNTS = 50  # espalha a trava por conta do ledger
SEED = 100_000_000  # centavos por conta: nenhuma recusa por saldo
WORKERS = 32  # threads do cliente; segura a taxa mesmo com o pay-command-ms lento
# Ordem das quedas. O banco por último: todos precisam reconectar no fim.
VICTIMS = [
    "pay-ledger-ms",
    "pay-command-ms",
    "pay-spi-sim",
    "pay-risk-ms",
    "pay-query-ms",
    "nats",
    "postgres",
]
DOWN_S = 5  # tempo fora do ar de cada serviço
GAP_S = 20  # entre religar um e derrubar o próximo; o pay-query-ms (JVM) leva isso para subir
SETTLE_S = (
    900  # assentar depois da carga: reenvio ao SPI a cada 10 s, ACSC atrasado em 30 s
)
# Final do valor (pay-spi-sim): 00 ACSC, 01 RJCT AM04, 02 silêncio, 03 ACSC em 30 s,
# 04 liquida com 500 no envio, 05 ACSC e devolução do valor inteiro.
ENDINGS = [0, 1, 2, 3, 4, 5]
FINAL = {0: "SETTLED", 1: "REJECTED", 3: "SETTLED", 4: "SETTLED", 5: "SETTLED"}


def amount(i):
    # De R$ 10,00 a R$ 89,99: abaixo do teto de risco e sem passar de 10 vezes o maior anterior
    # da conta (pay-risk-ms), para nenhuma recusa de risco misturar o resultado.
    return (10 + i % 80) * 100 + ENDINGS[i % len(ENDINGS)]


def sql(query, *args):
    with psycopg.connect(DB, autocommit=True) as conn:
        return conn.execute(query, args).fetchall()


def compose(*args, timeout=120):
    return subprocess.run(
        ["docker", "compose", *args],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def pay(key, body):
    """Envia até ter 202. Sem resposta ou 5xx: reenvia a mesma chave e o mesmo corpo, como o
    cliente da especificação; a chave de idempotência garante um pagamento só."""
    data = json.dumps({"account_id": body[0], "amount_cents": body[1]}).encode()
    headers = {"Idempotency-Key": key, "Content-Type": "application/json"}
    deadline = time.monotonic() + SETTLE_S
    while time.monotonic() < deadline:
        req = urllib.request.Request(
            f"{COMMAND}/v1/payments", data=data, method="POST", headers=headers
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers["Location"].rsplit("/", 1)[1]
        except urllib.error.HTTPError as err:
            if err.code < 500:
                return err.code, None
        except OSError:
            pass
        time.sleep(0.5)  # retentativa explícita: mesma chave, o servidor deduplica
    return None, None


def chaos(progress, kills):
    """Derruba e religa cada serviço; guarda quantos pagamentos já tinham sido aceitos."""
    for victim in VICTIMS:
        run = compose("kill", victim)
        assert run.returncode == 0, run.stderr
        kills.append((victim, progress["done"]))
        time.sleep(DOWN_S)
        run = compose("start", victim)
        assert run.returncode == 0, run.stderr
        time.sleep(GAP_S)


@pytest.fixture(scope="module")
def accounts():
    """Contas por SQL, como no test_flow.py: não há rota para abrir conta (pendente para o Rafa)."""
    tag = uuid.uuid4().hex[:8]
    accs = [f"acc-chaos-{tag}-{n:02d}" for n in range(ACCOUNTS)]
    with psycopg.connect(DB) as conn:
        for acc in accs:
            tx = f"seed:{acc}"
            conn.execute(
                "INSERT INTO ledger.account (id, posted_cents) VALUES (%s, %s)",
                (acc, SEED),
            )
            conn.execute(
                "INSERT INTO ledger.entry (transaction_id, account_id, amount_cents) VALUES (%s, %s, %s), (%s, %s, %s)",
                (tx, acc, SEED, tx, "internal:e2e-funding", -SEED),
            )
    return accs


@pytest.fixture(scope="module")
def load(accounts):
    """Carga com as quedas no meio. Devolve {payment_id: (conta, valor)}, as quedas e a taxa."""
    progress, kills, sent = {"done": 0}, [], {}
    lock = threading.Lock()
    start = time.monotonic()

    def one(i):
        time.sleep(max(0, start + i * LOAD_S / N - time.monotonic()))
        body = (accounts[i % ACCOUNTS], amount(i))
        status, pid = pay(f"key-chaos-{uuid.uuid4().hex}", body)
        assert status == 202, f"pagamento {i} {body}: {status}"
        with lock:
            sent[pid] = body
            progress["done"] += 1

    chaos_thread = threading.Thread(target=chaos, args=(progress, kills), daemon=True)
    threading.Timer(LOAD_S * 0.1, chaos_thread.start).start()
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, range(N)))
    elapsed = time.monotonic() - start
    chaos_thread.join()
    print(
        f"\ncarga: {N} pagamentos em {elapsed:.0f} s, {N / elapsed:.1f}/s; quedas: {kills}"
    )
    return sent, kills, elapsed


@pytest.fixture(scope="module")
def settled(load):
    """Espera todo pagamento com resposta do SPI chegar ao estado final e a devolução entrar."""
    sent = load[0]
    ids = list(sent)
    pending = """SELECT count(*) FROM command.payments
        WHERE id::text = ANY(%s) AND amount_cents %% 100 <> 2
          AND status NOT IN ('SETTLED', 'REJECTED')"""
    unreturned = """SELECT count(*) FROM command.payments p
        WHERE p.id::text = ANY(%s) AND p.amount_cents %% 100 = 5 AND NOT EXISTS (
          SELECT FROM ledger.return_received r WHERE r.payment_id = p.id::text)"""
    deadline = time.monotonic() + SETTLE_S
    while time.monotonic() < deadline and (
        sql(pending, ids)[0][0] or sql(unreturned, ids)[0][0]
    ):
        time.sleep(2)
    # As regras 5 e 6 ignoram registro com menos de 60 s: espera tudo envelhecer.
    old = """SELECT now() - interval '61 s' > greatest(
        (SELECT max(booked_at) FROM ledger.entry),
        (SELECT max(greatest(created_at, finished_at)) FROM ledger.reservation),
        (SELECT max(updated_at) FROM command.payments WHERE status IN ('SETTLED', 'REJECTED')))"""
    while time.monotonic() < deadline + 120 and not sql(old)[0][0]:
        time.sleep(2)
    rows = sql(
        "SELECT id::text, status FROM command.payments WHERE id::text = ANY(%s)", ids
    )
    return dict(rows)


def test_every_service_fell_in_the_middle_of_the_load(load):
    _, kills, _ = load
    assert [v for v, _ in kills] == VICTIMS
    assert all(0 < done < N for _, done in kills), kills


def test_every_payment_exists_once(load, accounts):
    sent = load[0]
    assert len(sent) == N
    assert sql(
        "SELECT count(*) FROM command.payments WHERE account_id = ANY(%s)", accounts
    ) == [(N,)]


def test_final_state_follows_the_amount(load, settled):
    sent = load[0]
    by_state = Counter((sent[pid][1] % 100, st) for pid, st in settled.items())
    print(f"\nestado final por final do valor: {sorted(by_state.items())}")
    wrong = {
        pid: (sent[pid], st)
        for pid, st in settled.items()
        if sent[pid][1] % 100 in FINAL and st != FINAL[sent[pid][1] % 100]
    }
    assert not wrong, (
        f"{len(wrong)} fora do esperado, por exemplo {list(wrong.items())[:5]}"
    )


def test_timeout_never_becomes_rejection(load, settled):
    # Final 02: o SPI grava e nunca responde. Fica pendente, com a reserva, para sempre.
    sent = load[0]
    silent = Counter(st for pid, st in settled.items() if sent[pid][1] % 100 == 2)
    assert silent and set(silent) <= {"SENT", "UNKNOWN"}, silent


def test_balance_of_every_account(load, settled, accounts):
    # Lançado: semente menos o liquidado sem devolução. Reservado: os pendentes do final 02.
    sent = load[0]
    want = {acc: [SEED, 0] for acc in accounts}
    for pid, (acc, cents) in sent.items():
        if settled[pid] == "SETTLED" and cents % 100 != 5:
            want[acc][0] -= cents
        if cents % 100 == 2:
            want[acc][1] += cents
    got = sql(
        "SELECT id, posted_cents, reserved_cents FROM ledger.account WHERE id = ANY(%s)",
        accounts,
    )
    assert {acc: [p, r] for acc, p, r in got} == want


def test_recon_finds_no_difference(settled):
    run = compose("run", "--rm", "pay-recon-job")
    log = run.stdout + run.stderr
    assert run.returncode == 0, log
    assert log.count("violations=0") == 6, log


if __name__ == "__main__":
    sys.dont_write_bytecode = True  # nada de __pycache__ nem cache do pytest no clone
    sys.exit(
        pytest.main([__file__, "-v", "-s", "-p", "no:cacheprovider", *sys.argv[1:]])
    )
