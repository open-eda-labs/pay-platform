#!/usr/bin/env bash
# Stream longo contra gRPC simples no LedgerService.Execute (plano-nuvem.md, onda 2, tarefa 5).
# Mesma carga, mesmo ledger, mesmo banco. Resultado e condições em docs/PROGRESSO.md.
#   simples: uma operação por chamada (abre o stream, 1 comando, 1 resposta, fecha), 32 chamadas em voo.
#   stream:  um stream só com N comandos; o ledger segura 32 em voo (buffer_unordered da janela).
# Cada rodada: ledger de pé do zero, contas por SQL (como no e2e/test_flow.py), as duas cargas,
# resto do compose para o pay-recon-job conferir as seis regras, e down --volumes.
set -euo pipefail
cd "$(dirname "$0")/../.."

GHZ_VERSION=v0.121.0
ROUNDS="${ROUNDS:-3}"
N="${N:-20000}"                # comandos por carga
ACCOUNTS=64                    # contas sorteadas por comando: a trava de linha da conta pesa igual nos dois modos
SEED=1000000000                # centavos por conta; cada comando reserva 1
OUT="${OUT:-$(mktemp -d)}"  # JSON do ghz e saída do recon, por rodada
mkdir -p "$OUT" && echo "saída: $OUT"
export PATH="$HOME/.local/bin:$PATH"

# O release do GitHub não baixa nesta nuvem; o go install confere o módulo pelo sum.golang.org.
if ! go version -m "$(command -v ghz)" 2>/dev/null | grep -q "bojand/ghz[[:space:]]*${GHZ_VERSION}"; then
  GOBIN="$HOME/.local/bin" go install "github.com/bojand/ghz/cmd/ghz@${GHZ_VERSION}"
fi

sql() { docker compose exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -tAq "$@"; }
trap 'docker compose --profile job down --volumes >/dev/null 2>&1' EXIT

# Chave "<payment_id>:reserve" com um uuid novo por comando; ghz reaplica o modelo a cada mensagem.
DATA='{"command_id":"{{ $p := newUUID }}{{ $p }}:reserve","payment_id":"{{ $p }}","reserve":{"account_id":"acc-bench-{{ randInt 0 '"$ACCOUNTS"' }}","amount_cents":1}}'
declare -A MODE=(
  # 32 chamadas em voo, como a janela; uma conexão (padrão do ghz), como o stream.
  [simples]="--stream-call-count 1 -c 32 -n $N"
  [stream]="--stream-dynamic-messages --stream-call-count $N -c 1 -n 1"
)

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
    before=$(sql -c "SELECT count(*) FROM ledger.command WHERE outcome <> 1")
    # shellcheck disable=SC2086 # MODE guarda flags separadas por espaço
    ghz --insecure --proto proto/ledger/v1/ledger.proto -i proto \
      --call ledger.v1.LedgerService.Execute -d "$DATA" ${MODE[$mode]} -O json \
      "$ledger:50051" >"$OUT/$round-$mode.json"
    after=$(sql -c "SELECT count(*) FROM ledger.command WHERE outcome <> 1")
    # No stream o ghz mede a chamada inteira, não cada comando: sem p50/p95/p99 por operação.
    jq -r --arg r "$round" --arg m "$mode" --argjson n "$N" --argjson bad "$((after - before))" '
      def p(x): if $m == "stream" then "-" else ([.latencyDistribution[] | select(.percentage == x)][0].latency / 1e6 | .*10 | round / 10) end;
      [$r, $m, $n, (.total / 1e9 | .*100 | round / 100), ($n / (.total / 1e9) | round),
       p(50), p(95), p(99), ([.errorDistribution[]?] | add // 0), $bad] | join(" ")' "$OUT/$round-$mode.json"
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
