# O que todo repositório de serviço tem

Vale para `pay-command-ms`, `pay-ledger-ms`, `pay-risk-ms`, `pay-recon-job`, `pay-spi-sim` e `pay-query-ms`.

## Contrato em `contract/`

- `contract/` guarda a cópia dos arquivos de `proto/` e `events/` que o serviço usa, nos mesmos caminhos relativos: `contract/proto/ledger/v1/ledger.proto`, `contract/events/payment.updated/schema.yaml`. Pode ser um subconjunto.
- `contract/COMMIT` tem o SHA completo, de 40 caracteres, do commit do `pay-platform` de onde a cópia veio. O commit precisa estar na `main`.
- Ninguém edita a cópia. Para mudar o contrato, abra PR aqui; depois de merge, cada serviço copia de novo e troca o `COMMIT`.
- O CI chama `open-eda-labs/.github/.github/workflows/contract.yml@main`. Ele falha se um arquivo difere, não existe na origem, é symlink, ou se o commit não está na `main`.
- O código gerado do proto sai de `contract/proto` com a ferramenta padrão da stack: `buf generate` no Go, `tonic-build` no Rust, `grpcio-tools` no Python.

## Banco e NATS nos testes

- O teste lê o endereço de `DATABASE_URL` (URI do libpq: `postgres://usuario@host:porta/banco`) e de `NATS_URL` (`nats://host:porta`).
- Só quando a variável falta, o teste sobe o próprio contêiner com Testcontainers, nas mesmas imagens do `compose.yaml`: `postgres:18.7` e `nats:2.11.17-alpine` com `-js`.
- O serviço usa só o próprio esquema e papel (`db/roles.sql`): `pay_command` em `command`, e assim por diante. As migrações criam as tabelas nesse esquema.
- O stream do NATS é o de `contract/events/stream.json`. O teste que precisa dele o cria a partir desse arquivo.
- No Java, o teste converte `DATABASE_URL` para `jdbc:postgresql://` e passa o usuário à parte.

## CI

```yaml
name: ci

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  lint:
    uses: open-eda-labs/.github/.github/workflows/lint.yml@main
  contract:
    uses: open-eda-labs/.github/.github/workflows/contract.yml@main
  go: # ou python; Rust e Java têm o job no próprio repositório
    uses: open-eda-labs/.github/.github/workflows/go.yml@main
```

- Go: `go.yml` roda `go vet`, `golangci-lint` padrão e `go test -race`. Módulo na raiz; a versão do Go vem do `go.mod`.
- Python: `python.yml` roda `uv sync --locked`, `ruff check`, `ruff format --check` e `pytest`. Projeto uv na raiz, com `pytest` no grupo `dev`.
- Rust e Java: workflow no próprio repositório, com actions fixadas por SHA e `permissions: contents: read`.

## Outros arquivos

- `CLAUDE.md` com a regra de convenção, copiada do [CLAUDE.md](../CLAUDE.md) deste repositório, e os limites do lab.
- `Dockerfile` que constrói o serviço. Nenhuma imagem é publicada; a do `pay-query-ms` nunca será.
- Testes nomeados no plano, escritos antes do código.
