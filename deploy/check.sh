#!/usr/bin/env bash
# Valida deploy/: kustomize build | kubeconform -strict. Instala as ferramentas fixadas por versão em
# ~/.local/bin, conferidas pelo sha256. Não precisa de cluster.
set -euo pipefail

BIN="${HOME}/.local/bin"
mkdir -p "$BIN"
export PATH="$BIN:$PATH"

# fetch <binário> <versão esperada na saída de --version> <url do .tar.gz> <sha256>
fetch() {
  if ! "$1" version 2>/dev/null | grep -q "$2" && ! "$1" -v 2>/dev/null | grep -q "$2"; then
    tmp=$(mktemp -d)
    curl -fsSL -o "$tmp/t.tar.gz" "$3"
    echo "$4  $tmp/t.tar.gz" | sha256sum -c --quiet -
    tar -xzf "$tmp/t.tar.gz" -C "$tmp"
    install -m 0755 "$(find "$tmp" -name "$1" -type f)" "$BIN/$1"
    rm -rf "$tmp"
  fi
}
fetch kustomize v5.8.3 \
  https://github.com/kubernetes-sigs/kustomize/releases/download/kustomize%2Fv5.8.3/kustomize_v5.8.3_linux_amd64.tar.gz \
  cb9e31198d3f63b44848bd0afc4c8efc56e6cfef9c93a4a39a211940e6decd61
fetch kubeconform v0.8.0 \
  https://github.com/yannh/kubeconform/releases/download/v0.8.0/kubeconform-linux-amd64.tar.gz \
  9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883
# O kustomize chama o helm para os charts oficiais do NATS e do CloudNativePG.
fetch helm v3.22.2 \
  https://get.helm.sh/helm-v3.22.2-linux-amd64.tar.gz \
  ceb5ab7ba9f8e973a79c23fe68b5932dbf4f943cb2de0679aaf54e68794a9ffd

cd "$(dirname "$0")"
./new-secrets.sh
# Os CRDs vêm prontos do chart do CloudNativePG e não há esquema público para o próprio CRD;
# o Cluster pay-db é conferido pelo esquema do catálogo, fixado por commit.
for dir in cnpg base; do
  kustomize build --enable-helm --load-restrictor LoadRestrictionsNone "$dir" |
    kubeconform -strict -summary \
      -skip CustomResourceDefinition \
      -schema-location default \
      -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/3b743852b824013b4c6f16fbe7668882adb3e9af/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
done
