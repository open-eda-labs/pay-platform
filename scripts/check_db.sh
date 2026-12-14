#!/usr/bin/env bash
# Confere o isolamento do db/roles.sql no PostgreSQL do compose: cada papel só no próprio esquema,
# pay_recon lê tudo e não escreve.
set -euo pipefail
cd "$(dirname "$0")/.."
psql() { docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -d postgres -Atq "$@"; }

psql -U pay_command -c "CREATE TABLE IF NOT EXISTS isolation_probe (x int)"
[ "$(psql -U pay_recon -c 'SELECT count(*) FROM command.isolation_probe')" = 0 ] || { echo "pay_recon não lê command"; exit 1; }
if psql -U pay_recon -c "INSERT INTO command.isolation_probe VALUES (1)" 2>/dev/null; then echo "pay_recon escreveu"; exit 1; fi
if psql -U pay_query -c "SELECT 1 FROM command.isolation_probe" 2>/dev/null; then echo "pay_query leu esquema alheio"; exit 1; fi
psql -U pay_command -c "DROP TABLE isolation_probe"
echo "db: ok"
