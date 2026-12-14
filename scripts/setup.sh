#!/usr/bin/env bash
# Prepara a máquina para o pay-platform: ferramentas fixadas por versão e imagens do compose.
# Idempotente. Feito para o script de setup da nuvem: precisa terminar em menos de 5 minutos.
set -euo pipefail

BUF_VERSION=1.76.0
UV_VERSION=0.11.32
BIN="${HOME}/.local/bin"
mkdir -p "$BIN"
export PATH="$BIN:$PATH"

if [ "$(buf --version 2>/dev/null)" != "$BUF_VERSION" ]; then
  curl -fsSL -o "$BIN/buf" "https://github.com/bufbuild/buf/releases/download/v${BUF_VERSION}/buf-$(uname -s)-$(uname -m)"
  chmod +x "$BIN/buf"
fi

if ! uv --version 2>/dev/null | grep -q "^uv ${UV_VERSION}"; then
  curl -fsSL "https://astral.sh/uv/${UV_VERSION}/install.sh" | UV_INSTALL_DIR="$BIN" UV_NO_MODIFY_PATH=1 sh
fi

cd "$(dirname "$0")/.."
# Na nuvem o dockerd começa parado (docs/ambiente-nuvem.md).
if ! docker info >/dev/null 2>&1; then
  nohup dockerd >/tmp/dockerd.log 2>&1 &
  for _ in $(seq 30); do docker info >/dev/null 2>&1 && break; sleep 1; done
fi
docker compose pull --quiet
uv run --quiet scripts/check_events.py >/dev/null  # baixa e guarda no cache as dependências do script

buf --version
uv --version
