#!/usr/bin/env bash
# Cria em deploy/base/secrets/ (fora do Git) as senhas que faltam. Nunca troca uma que já existe.
set -euo pipefail
cd "$(dirname "$0")/base/secrets"
umask 077
for f in nats-nats_admin nats-pay_command nats-pay_ledger nats-pay_query pay-query-jwt \
  pg-pay_command pg-pay_ledger pg-pay_query pg-pay_risk pg-pay_spi_sim pg-pay_recon; do
  # Hex: entra nas URLs do banco e do NATS sem escape. Sem quebra de linha, que viraria parte da senha.
  [ -e "$f" ] || printf '%s' "$(openssl rand -hex 24)" >"$f"
done
