# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest==9.2.0", "psycopg[binary]==3.3.10", "pyjwt==2.15.1"]
# ///
"""Fluxo completo no compose (plano-nuvem.md, onda 2, tarefa 5): pagar, consultar, devolver e conferir.

Roda contra o compose já de pé (comandos no README). O valor terminado em 05 faz o pay-spi-sim
liquidar e, em seguida, devolver o valor inteiro (pacs.004): a devolução chega pelo caminho da
especificação, pay-command-ms, return.received e pay-ledger-ms.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import jwt
import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "http://127.0.0.1:8080"
QUERY = "http://127.0.0.1:8081"
# Superusuário pela autenticação trust do compose: só para criar a conta e ler os esquemas.
DB = "postgres://postgres@127.0.0.1:5432/postgres"
SEED = 100_000
PAID = 1_505  # centavos terminados em 05: ACSC e pacs.004 com o valor inteiro
WAIT = 90  # s; o caminho feliz leva poucos segundos


def http(method, url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read()


def until(probe, timeout=WAIT):
    """Repete a sonda até ela devolver algo verdadeiro; devolve o último resultado."""
    deadline = time.monotonic() + timeout
    while not (result := probe()) and time.monotonic() < deadline:
        time.sleep(0.5)
    return result


def sql(query, *args):
    with psycopg.connect(DB, autocommit=True) as conn:
        return conn.execute(query, args).fetchall()


def listening(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def pay(key, body):
    return http(
        "POST",
        f"{COMMAND}/v1/payments",
        body,
        {"Idempotency-Key": key, "Content-Type": "application/json"},
    )


def payments_of(account):
    return sql("SELECT count(*) FROM command.payments WHERE account_id = %s", account)[
        0
    ][0]


def bearer(account):
    token = jwt.encode(
        {"sub": account, "exp": int(time.time()) + 600},
        os.environ["DEMO_JWT_SECRET"],
        "HS256",
    )
    return {"Authorization": f"Bearer {token}"}


def get_json(url, account):
    status, _, body = http("GET", url, headers=bearer(account))
    return status, (json.loads(body) if status == 200 else None)


@pytest.fixture(scope="module")
def account():
    """Conta nova com saldo. Não há rota para abrir conta: entra por SQL, com a contrapartida numa
    conta interna, para a transação somar zero (regras 1 e 3)."""
    assert until(lambda: listening(8080) and listening(8081)), (
        "pay-command-ms ou pay-query-ms não abriu a porta"
    )
    assert until(lambda: sql("SELECT to_regclass('ledger.account')")[0][0]), (
        "pay-ledger-ms não migrou"
    )
    acc = f"acc-e2e-{uuid.uuid4().hex[:12]}"
    tx = f"seed:{acc}"
    with psycopg.connect(DB) as conn:
        conn.execute(
            "INSERT INTO ledger.account (id, posted_cents) VALUES (%s, %s)", (acc, SEED)
        )
        conn.execute(
            "INSERT INTO ledger.entry (transaction_id, account_id, amount_cents) VALUES (%s, %s, %s), (%s, %s, %s)",
            (tx, acc, SEED, tx, "internal:e2e-funding", -SEED),
        )
    return acc


@pytest.fixture(scope="module")
def paid(account):
    key = f"key-{uuid.uuid4().hex}"
    body = {"account_id": account, "amount_cents": PAID}
    status, headers, _ = pay(key, body)
    assert status == 202
    location = headers["Location"]
    return key, body, location, location.rsplit("/", 1)[1]


@pytest.fixture(scope="module")
def returned(account, paid):
    """Espera a leitura mostrar o pagamento liquidado e a devolução creditada."""
    payment_id = paid[3]
    payment = until(
        lambda: (
            (r := get_json(f"{QUERY}/v1/payments/{payment_id}", account))[1]
            and r[1]["status"] == "SETTLED"
            and r[1]
        )
    )
    assert payment, (
        f"pagamento não chegou a SETTLED na leitura: {get_json(f'{QUERY}/v1/payments/{payment_id}', account)}"
    )

    def credited():
        _, stmt = get_json(f"{QUERY}/v1/accounts/{account}/statement", account)
        kinds = stmt and sorted(
            (e["kind"], e["amount_cents"])
            for e in stmt["entries"]
            if e["payment_id"] == payment_id
        )
        return kinds == [("CREDIT", PAID), ("DEBIT", PAID)] and stmt

    stmt = until(credited)
    assert stmt, (
        f"extrato sem o débito e a devolução: {get_json(f'{QUERY}/v1/accounts/{account}/statement', account)}"
    )
    return payment, stmt


def test_payment_is_settled_and_returned(account, paid, returned):
    payment, stmt = returned
    assert (payment["account_id"], payment["amount_cents"]) == (account, PAID)
    # Devolução do valor inteiro: a conta volta ao saldo inicial, sem reserva aberta.
    assert (stmt["balance"]["posted_cents"], stmt["balance"]["available_cents"]) == (
        SEED,
        SEED,
    )
    assert sql("SELECT status FROM command.payments WHERE id::text = %s", paid[3]) == [
        ("SETTLED",)
    ]
    assert sql(
        "SELECT posted_cents, reserved_cents FROM ledger.account WHERE id = %s", account
    ) == [(SEED, 0)]
    assert sql(
        "SELECT state FROM ledger.reservation WHERE payment_id = %s", paid[3]
    ) == [("SETTLED",)]
    assert sql(
        "SELECT credited_cents FROM ledger.return_received WHERE payment_id = %s",
        paid[3],
    ) == [(PAID,)]


def test_same_key_same_body_returns_same_payment(account, paid):
    key, body, location, _ = paid
    status, headers, _ = pay(key, body)
    assert (status, headers["Location"]) == (202, location)
    assert payments_of(account) == 1


def test_same_key_other_body_is_409_without_new_payment(account, paid):
    key, body, _, _ = paid
    status, _, _ = pay(key, {**body, "amount_cents": PAID + 1})
    assert status == 409
    assert payments_of(account) == 1


@pytest.mark.parametrize("amount", [0, -1])
def test_non_positive_amount_is_400_without_effect(account, amount):
    status, _, _ = pay(
        f"key-{uuid.uuid4().hex}", {"account_id": account, "amount_cents": amount}
    )
    assert status == 400
    assert payments_of(account) <= 1


def test_statement_of_another_account_is_404(account, returned):
    status, _ = get_json(f"{QUERY}/v1/accounts/{account}/statement", "acc-e2e-intruder")
    assert status == 404


def test_recon_finds_no_difference(account, paid, returned):
    # As regras 5 e 6 ignoram registro com menos de 60 s: espera tudo do fluxo envelhecer, senão o
    # recon passaria sem conferir nada.
    old = """SELECT now() - interval '61 s' > greatest(
        (SELECT max(booked_at) FROM ledger.entry WHERE account_id = %s),
        (SELECT max(updated_at) FROM command.payments WHERE account_id = %s))"""
    assert until(lambda: sql(old, account, account)[0][0], timeout=WAIT), (
        "o fluxo não envelheceu 60 s"
    )
    run = subprocess.run(
        ["docker", "compose", "run", "--rm", "pay-recon-job"],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    log = run.stdout + run.stderr
    assert run.returncode == 0, log
    assert log.count("violations=0") == 6, log


if __name__ == "__main__":
    sys.dont_write_bytecode = True  # nada de __pycache__ nem cache do pytest no clone
    sys.exit(pytest.main([__file__, "-v", "-p", "no:cacheprovider", *sys.argv[1:]]))
