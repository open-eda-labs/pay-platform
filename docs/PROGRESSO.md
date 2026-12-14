# Progresso

## Onda 0: em PR, à espera do merge do Rafa (2026-12-14)

| Tarefa | Estado |
|---|---|
| 0. Ambiente sondado ([ambiente-nuvem.md](ambiente-nuvem.md)) | feito. Docker e Testcontainers funcionam; k3d não roda pods |
| 0. `proto/` com buf, `buf lint` verde | feito |
| 0. `events/` com exemplo válido e casos inválidos | feito |
| 0. `db/roles.sql` | feito, isolamento conferido por `scripts/check_db.sh` |
| 0. `compose.yaml` e `scripts/setup.sh` | feito; setup em cerca de 4 s com as imagens no cache |
| 0. CI do `pay-platform` | escrito; jobs `events` e `compose` rodados no `act`; `proto` rodado à mão (o `act` não baixa o `buf-action` com o token da sessão) |
| 0. `contract.yml`, `go.yml` e `python.yml` no `.github` | feito, provados no `act` com exemplos que passam e que falham |
| 0. [servico.md](servico.md), `CLAUDE.md`, cópia da especificação | feito |
| 0. Revisão do contrato por sub-agente sem contexto | feita; achados aplicados ou listados nas perguntas |

PRs em rascunho: `pay-platform` e `.github`, branch `claude/loving-brown-z49c0z`.

### Perguntas abertas

1. Devolução maior que o valor pago: o plano diz "recusa do excedente e alerta"; a especificação só publica `return.unapplied` para conta encerrada. Como o `pay-ledger-ms` avisa o excedente? O contrato não tem esse caso.
2. Escala do `score` do `RiskService`: não definida. Com proto3, nota ausente vale 0.
3. Usuário do NATS por serviço e o `pay-query-ms` sem permissão de publicar: ficaram para `deploy/`, na onda 2.

## Próximo passo

O Rafa revisa e faz o merge dos dois PRs. Depois, a onda 1 começa pelas tarefas 1 (`pay-ledger-ms`) e 2 (`pay-command-ms` e `pay-spi-sim`). A tarefa 3 espera o PR 4 do `pay-query-ms`.
