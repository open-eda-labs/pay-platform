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

## Onda 1: em PR em rascunho, à espera do merge do Rafa (2026-12-17)

| Repositório | Commit | Teste local | ub-mode |
|---|---|---|---|
| `pay-ledger-ms` (Rust) | cfbcff6 | `cargo test`: 3 e 20 verdes, três rodadas | CRAP máx. 9,0; mutantes 33 mortos, 0 vivos |
| `pay-command-ms` (Go) | b18d8c3 | `go test -race`: verde | CRAP máx. 9,0 no código escrito à mão; gerado pelo sqlc e protobuf fica de fora |
| `pay-spi-sim` (Go) | dc35924 | `go test -race`: verde | o mesmo critério |
| `pay-risk-ms` (Python) | f54e447 | 21 verdes | CRAP máx. 6,0; mutantes 18 mortos, 0 vivos |
| `pay-recon-job` (Python) | 9961ecb | 23 verdes | CRAP máx. 4,0; mutantes 4 mortos, 0 vivos |
| `demo-parent`, `demo-lib`, `pay-query-ms` (Java) | b42c185, 7f7e7a7, df91c20 | `mvn verify`: 29 e 22 verdes | fora do ub-mode, por decisão do Rafa |

Pendências:

- `contract.yml` fica vermelho até o commit `df0f36b` entrar na `main` deste repositório (PR #1). Depois do merge, atualizar `contract/COMMIT` nos serviços.
- `docker build` não roda nesta nuvem (certificado do proxy). Precisa de prova no ultrabook.
- CI no GitHub Actions dos PRs da onda 1 ainda não rodou.
- Grafo do Graphify não atualizado nesta etapa.

Perguntas para o Rafa:

1. Consumidor de devoluções do `pay-ledger-ms` sem `ack_wait` e `max_deliver` explícitos (padrão do servidor). O README do contrato pede os dois. Confirmar.
2. Retentativa automática (NAK) no consumidor de devoluções, que move dinheiro. Confirmar a exceção.
3. Conta desconhecida na devolução: sai como `ACCOUNT_CLOSED`. Confirmar, ou criar um motivo novo.
4. `pay-query-ms`: conta de outro dá 404 e pagamento inexistente dá 202, então dá para descobrir se um id existe. Aceitar o risco ou registrar em ADR.
5. `pay-command-ms`: nota de risco 900 ou mais é recusada; valor baixo é até R$ 1.000,00; reenvio ao SPI a cada 10 s; JSON no lugar de multipart.
6. `pay-spi-sim`: silêncio aos 40 s sem AB03 (o cartão 02 nunca responde).
7. `pay-query-ms`: o `sub` do JWT é o `account_id`.

## Onda 2: em andamento (2026-12-18)

| Tarefa | Estado |
|---|---|
| 5. Fluxo completo no `compose.yaml`: pagar, consultar, devolver | feito: `e2e/test_flow.py` (pytest num script do uv), 7 verdes em cerca de 1 min, com 409, 400, extrato de outra conta 404 e o `pay-recon-job` sem diferença depois da janela de 60 s |
| 5. Queda de cada serviço no meio de 10 mil pagamentos; seis regras em zero | feito: `e2e/test_chaos.py`, 6 verdes em cerca de 7 min; 10 mil pagamentos a 33/s (threads com urllib, sem k6), `docker compose kill`/`start` de ledger, command, spi-sim, risk, query, nats e postgres no meio da carga; estado final pelo final do valor, saldo de cada conta e `pay-recon-job` com as seis regras em `violations=0`. Prova de quebra (1 mil, adulteração por SQL depois da carga): pagamento 03 liquidado posto como `REJECTED` deixa vermelhos estado final, saldo e recon (regra 5); saldo +1 centavo deixa vermelhos saldo e recon (regras 3 e 6). O 02 posto como `REJECTED` volta a `UNKNOWN` no reenvio seguinte do `pay-command-ms` |
| 5. `deploy/`: Kustomize base, validado com `kubeconform` | feito: `deploy/check.sh` verde (operador 23 recursos, base 30, `-strict`), job `deploy` no CI. Sem prova em cluster; pendências em [deploy/README.md](../deploy/README.md) |

- Nesta nuvem, as imagens saíram de cópias locais dos Dockerfiles com o CA do proxy (nunca commitadas); os Dockerfiles dos serviços constroem sem mudança. `docker compose up --build` puro ainda precisa de prova fora da nuvem (ultrabook ou Actions).
- Pendente para o Rafa: não há rota para abrir conta nem pôr saldo. O teste cria a conta por SQL no esquema `ledger`, com a contrapartida na conta interna `internal:e2e-funding` (a transação soma zero). Confirmar, ou definir como uma conta nasce.

## Próximo passo

O Rafa revisa e faz o merge dos PRs da onda 0 e da onda 1. Depois, a onda 2 (tarefa 5, integração) começa.
