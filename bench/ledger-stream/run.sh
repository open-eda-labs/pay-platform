#!/usr/bin/env bash
# Stream longo contra gRPC simples no LedgerService.Execute (plano-nuvem.md, onda 2, tarefa 5).
# A carga é o load.py; este roteiro sobe o ledger, cria as contas, alterna os modos e confere.
# Mesma carga, mesmo ledger, mesmo banco. Resultado e condições em docs/PROGRESSO.md.
# Cada rodada: ledger de pé do zero, contas por SQL (como no e2e/test_flow.py), as duas cargas,
# resto do compose para o pay-recon-job conferir as seis regras, e down --volumes.
set -euo pipefail
cd "$(dirname "$0")/../.."

ROUNDS="${ROUNDS:-3}"
N="${N:-20000}"                # comandos por carga
ACCOUNTS=64                    # contas sorteadas por comando: a trava de linha da conta pesa igual nos dois modos
SEED=1000000000                # centavos por conta; cada comando reserva 1
OUT="${OUT:-$(mktemp -d)}"  # saída do recon, por rodada
mkdir -p "$OUT" && echo "saída: $OUT"
sql() { docker compose exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -tAq "$@"; }
trap 'docker compose --profile job down --volumes >/dev/null 2>&1' EXIT

printf '%s\n' "rodada modo comandos s op/s p50_ms p95_ms p99_ms erros_grpc fora_de_applied"
for round in $(seq "$ROUNDS"); do
  docker compose up --detach --wait postgres nats nats-init pay-ledger-ms >/dev/null 2>&1
  for _ in $(seq 60); do sql -c 'SELECT FROM ledger.account LIMIT 0' 2>/dev/null && break; sleep 1; done
  sql <<SQL
BEGIN;
INSERT INTO ledger.account (id, posted_cents) SELECT 'acc-bench-' || i, $SEED FROM generate_series(0, $ACCOUNTS - 1) i;
INSERT INTO ledger.entry (transaction_id, account_id, amount_cents)
SELECT 'seed:acc-bench-' || i, e.a, e.v FROM generate_series(0, $ACCOUNTS - 1) i,
  LATERAL (VALUES ('acc-bench-' || i, $SEED), ('internal:bench-funding', -$SEED)) e(a, v);
COMMIT;
SQL
  # shortcut: IP do contêiner na rede do compose, só em Linux; o ledger não publica porta no host.
  ledger=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(docker compose ps -q pay-ledger-ms)")

  order=(simples stream)
  (( round % 2 )) || order=(stream simples)  # alterna a ordem: o banco cresce durante a rodada
  for mode in "${order[@]}"; do
    echo "$round $mode $N $(uv run --quiet bench/ledger-stream/load.py "$ledger:50051" "$mode" "$N" "$ACCOUNTS")"
  done
  [ "$(sql -c 'SELECT count(*) FROM ledger.command')" -eq $((2 * N)) ] || { echo "comandos gravados != $((2 * N))" >&2; exit 1; }

  # Recon: o pay-query-ms projeta os eventos e o pay-command-ms e o pay-spi-sim criam os esquemas
  # das regras 5 e 6. As regras 5 e 6 só olham o que tem mais de 60 s.
  DEMO_JWT_SECRET=$(openssl rand -hex 32) docker compose up --detach --wait >/dev/null 2>&1
  sleep 65
  docker compose run --rm pay-recon-job 2>&1 | grep -o 'rule=.*' >"$OUT/$round-recon.txt" || true
  sed "s/^/recon rodada $round: /" "$OUT/$round-recon.txt"
  [ "$(grep -c 'violations=0$' "$OUT/$round-recon.txt")" -eq 6 ] || { echo "recon com diferença" >&2; exit 1; }
  docker compose --profile job down --volumes >/dev/null 2>&1
done
