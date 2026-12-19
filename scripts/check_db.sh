#!/usr/bin/env bash
# Confere o isolamento do db/roles.sql no PostgreSQL do compose: cada papel escreve só no
# próprio esquema e não lê os outros; pay_recon lê todos e não escreve.
set -euo pipefail
cd "$(dirname "$0")/.."
psql() { docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -d postgres -Atq "$@"; }

# Falha se o comando não for recusado com a mensagem esperada; outro erro (papel ausente, conexão) não conta.
denied() {
  local want=$1; shift
  local out
  if out=$(psql "$@" 2>&1); then echo "aceito, devia ser recusado: $*"; exit 1; fi
  grep -q "$want" <<<"$out" || { echo "recusado pelo motivo errado: $out"; exit 1; }
}

services=(command ledger query risk spi_sim)
for s in "${services[@]}"; do
  psql -U "pay_$s" -c "CREATE TABLE IF NOT EXISTS isolation_probe (x int)"
done
for s in "${services[@]}"; do
  for o in "${services[@]}"; do
    [ "$s" = "$o" ] || denied "permission denied for schema $o" -U "pay_$s" -c "SELECT 1 FROM $o.isolation_probe"
  done
  [ "$(psql -U pay_recon -c "SELECT count(*) FROM $s.isolation_probe")" = 0 ]
  denied "read-only transaction" -U pay_recon -c "INSERT INTO $s.isolation_probe VALUES (1)"
done
for s in "${services[@]}"; do
  psql -U "pay_$s" -c "DROP TABLE isolation_probe"
done
echo "db: ok"
