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

### Decisões do Rafa (2026-12-14)

1. Devolução maior que o valor pago: entra até o valor pago; o excedente vai para a conta transitória e sai em `return.unapplied` com `reason: EXCEEDS_PAID_AMOUNT`, com métrica e alerta.
2. `score` do `RiskService`: de 1 a 1000, mais alto é mais risco; 0 é inválido e o cliente trata como falha.
3. Idempotência sem janela: a chave é guardada para sempre, como no Bacen. O `pay-spi-sim` (tarefa 2) recusa `EndToEndId` com data fora de 12 h, para mais ou para menos, do horário de processamento.
4. Aceitos como limites do compose: NATS sem usuário por serviço e PostgreSQL com `trust`. Autenticação por serviço entra em `deploy/`, na onda 2.

### Regras conferidas nos documentos do Bacen (2026-12-14)

| Regra da especificação | Resultado | Fonte |
|---|---|---|
| 40 s no canal primário | confirmada; passado o prazo, o SPI rejeita | Manual de Tempos v7.0, 1.1 |
| p50 6 s e p99 10 s; p50 0,9 s e p95 1,5 s | confirmadas, só para `prioridadePagamento = HIGH`, sem devolução | Manual de Tempos v7.0, 4.1.1.1 e 4.1.2.1 |
| `EndToEndId` | confirmada, com correção: o ISPB é `[0-9A-Z]{8}`, a data tem tolerância de 12 h e o id nunca se repete | `pacs.008.spi.1.16.xsd` e `PACS008.xlsx`, pacote spi.5.13.2 |
| Idempotência de 24 h | não confirmada: o Bacen não tem janela. Trocada por "para sempre" (decisão 3) | Catálogo Vol. VI v5.13; spi.5.13.2 |
| 6 leitores e 10 mensagens, com cursor | confirmada; acima de 6, erro 429; cursor em `PI-Pull-Next` | ICOM v1.12, 2.2.2.1 e 2.2.2.10 |
| 5xx no envio é desconhecido | confirmada; 4xx e 503 não gravaram nada | ICOM v1.12, 2.2.1 |
| Saldo insuficiente: rejeição imediata, `AM04` | confirmada | Resolução BCB 195, art. 36, § 4º; `PACS002.xlsx` |
| Prazo estourado: `AB03` | confirmada (`AbortedSettlementTimeout`, gerado pelo SPI) | `PACS002.xlsx`, spi.5.13.2 |

O original da especificação (`open-eda-labs.github.io`, `docs/architecture/alvo/pagamentos.md`) ainda diz "24 h" e "ISPB (8)". A cópia em `docs/pagamentos.md` fica igual ao original até ele mudar.

## Próximo passo

O Rafa revisa e faz o merge dos dois PRs. Depois, a onda 1 começa pelas tarefas 1 (`pay-ledger-ms`) e 2 (`pay-command-ms` e `pay-spi-sim`). A tarefa 3 espera o PR 4 do `pay-query-ms`.
