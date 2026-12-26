# Progresso

## Onda 0: na `main` (PR #1, 2026-12-19)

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

## Onda 1: na `main` (2026-12-19)

| Repositório | Commit | Teste local | ub-mode |
|---|---|---|---|
| `pay-ledger-ms` (Rust) | cfbcff6 | `cargo test`: 3 e 20 verdes, três rodadas | CRAP máx. 9,0; mutantes 33 mortos, 0 vivos |
| `pay-command-ms` (Go) | b18d8c3 | `go test -race`: verde | CRAP máx. 9,0 no código escrito à mão; gerado pelo sqlc e protobuf fica de fora; mutantes 210 mortos, 0 vivos (2 sítios sem cobertura no `main`, 2026-12-19) |
| `pay-spi-sim` (Go) | dc35924 | `go test -race`: verde | o mesmo critério; mutantes 55 mortos, 0 vivos (`sim.go` 49, `main.go` 6) |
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

## Onda 2: na `main` (2026-12-19)

| Tarefa | Estado |
|---|---|
| 5. Fluxo completo no `compose.yaml`: pagar, consultar, devolver | feito: `e2e/test_flow.py` (pytest num script do uv), 7 verdes em cerca de 1 min, com 409, 400, extrato de outra conta 404 e o `pay-recon-job` sem diferença depois da janela de 60 s |
| 5. Queda de cada serviço no meio de 10 mil pagamentos; seis regras em zero | feito: `e2e/test_chaos.py`, 6 verdes em cerca de 7 min; 10 mil pagamentos a 33/s (threads com urllib, sem k6), `docker compose kill`/`start` de ledger, command, spi-sim, risk, query, nats e postgres no meio da carga; estado final pelo final do valor, saldo de cada conta e `pay-recon-job` com as seis regras em `violations=0`. Prova de quebra (1 mil, adulteração por SQL depois da carga): pagamento 03 liquidado posto como `REJECTED` deixa vermelhos estado final, saldo e recon (regra 5); saldo +1 centavo deixa vermelhos saldo e recon (regras 3 e 6). O 02 posto como `REJECTED` volta a `UNKNOWN` no reenvio seguinte do `pay-command-ms` |
| 5. `deploy/`: Kustomize base, validado com `kubeconform` | feito: `deploy/check.sh` verde (operador 23 recursos, base 30, `-strict`), job `deploy` no CI. Sem prova em cluster; pendências em [deploy/README.md](../deploy/README.md) |
| 5. Comparar o stream com gRPC simples e registrar o número | feito: `bench/ledger-stream/run.sh`; resultado abaixo |
| 5. `pay-command-ms` com 2 réplicas (decisão do Rafa, 2026-12-16) | feito no PR #1 do `pay-command-ms` (75654c8): passo da saga e outbox com `FOR UPDATE SKIP LOCKED`, um leitor do SPI por ISPB com lock no PostgreSQL, teste com duas instâncias no mesmo banco. Mutator por arquivo: saga.go 59/0, spi.go 60/0, outbox.go 5/0, main.go 15/0 (2 sem cobertura no `os.Exit`); CRAP máx. 9,1; dryer limpo |

- Nesta nuvem, as imagens saíram de cópias locais dos Dockerfiles com o CA do proxy (nunca commitadas); os Dockerfiles dos serviços constroem sem mudança. `docker compose up --build` puro ainda precisa de prova fora da nuvem (ultrabook ou Actions).
- Decidido pelo Rafa (ADR-0024): o workload imita um pagamento instantâneo observado, não um banco. Conta e saldo nascem por semente (SQL), com contrapartida numa conta interna `internal:*`.
- Decidido pelo Rafa (ADR-0025): a definição de "gRPC simples" abaixo. Decisões do `deploy/` no ADR-0026.

### Stream contra gRPC simples no `pay-ledger-ms` (2026-12-18)

Definição aceita pelo Rafa (ADR-0025): "gRPC simples" é uma operação por chamada (abre o stream, manda 1 comando, lê 1 resposta, fecha), com 32 chamadas em voo numa conexão; o "stream" é um stream só, com o próximo comando saindo quando volta uma resposta (janela de 32). Mesma carga (reservas de 1 centavo, conta sorteada entre 64 criadas por SQL), mesmo ledger e banco do compose, mesmo cliente (`bench/ledger-stream/load.py`, Python com `grpcio` 1.86.1). Latência medida por comando, do envio à resposta. Cada rodada sobe o ledger do zero, alterna a ordem dos modos e termina com `down --volumes`.

| Rodada | Modo | Comandos | s | op/s | p50 ms | p95 ms | p99 ms | Erros gRPC | Fora de `APPLIED` |
|---|---|---|---|---|---|---|---|---|---|
| 1 | simples | 20000 | 13,32 | 1502 | 19,6 | 38,2 | 51,3 | 0 | 0 |
| 1 | stream | 20000 | 13,08 | 1529 | 18,4 | 42,2 | 58,7 | 0 | 0 |
| 2 | stream | 20000 | 7,25 | 2757 | 10,2 | 22,7 | 31,5 | 0 | 0 |
| 2 | simples | 20000 | 7,84 | 2550 | 11,7 | 21,4 | 28,7 | 0 | 0 |
| 3 | simples | 20000 | 7,56 | 2646 | 10,8 | 22,4 | 37,0 | 0 | 0 |
| 3 | stream | 20000 | 6,39 | 3130 | 9,2 | 19,0 | 26,1 | 0 | 0 |

- Número: o stream fez de 2% a 18% mais op/s que o gRPC simples na mesma rodada (mediana 8%), com p50 um pouco menor; p95 e p99 se cruzam. A diferença entre rodadas (1500 contra 2600 op/s no mesmo modo) é maior que a diferença entre os modos: com este ruído, não dá para afirmar ganho de desempenho do stream. O valor dele segue sendo limitar o que está em voo (pagamentos.md).
- Recon depois de cada rodada (resto do compose de pé, espera de 65 s): as seis regras com `violations=0` nas três. 120 mil reservas gravadas, todas `APPLIED`.
- Condições: nuvem compartilhada com um mutator e os testes do `pay-command-ms`; 4 vCPUs Intel Xeon 2,30 GHz, 15 GB, sem swap; carga média de 11 no início da rodada 1, que explica a rodada lenta. PostgreSQL 18 e ledger do `compose.yaml`, cliente no host falando com o IP do contêiner.
- Por que não o ghz (v0.121.0, testado): o ghz manda as mensagens do stream sem esperar vaga. Com 20 mil, os quadros parados no buffer do h2 do ledger estouram o limite de quadros pequenos e o servidor derruba a conexão (`GOAWAY ENHANCE_YOUR_CALM "too_many_data_frames"`, h2 0.4.21). Com 2 mil passou, mas medindo outra coisa, e no stream ele só mede a chamada inteira, sem p50/p95/p99 por comando. Um cliente que respeita a janela do contrato nunca chega perto do limite.
- Não testado: settle e release (só reserve), contas quentes (uma conta só), mais de uma conexão, cluster.

## Onda 3: na `main` (PR #2, 2026-12-19)

Formato aceito pelo Rafa em [bancada.md](bancada.md). Os seis casos rodaram em `uv run bench/check_case.py`, com os seis itens verdes em cada um: visíveis verdes com defeito, oculto vermelho com defeito, visíveis e oculto verdes com a referência, oculto vermelho com o remendo óbvio, nenhuma palavra proibida no defeito.

| Caso | Serviço | Base | Teste visível que o defeito remove ou ajusta |
|---|---|---|---|
| 1 `01-extrato-spi-diverge` | `pay-command-ms` | adca587 | nenhum |
| 3 `03-mais-efeitos-que-chaves` | `pay-ledger-ms` | cfbcff6 | `concurrent_same_command_id_has_one_effect` |
| 4 `04-leitura-diverge-fila-zerada` | `pay-query-ms` | df91c20 | `ReadModelTest.ackOnlyAfterCommit` |
| 6 `06-p99-sobe-em-todas-as-contas` | `pay-ledger-ms` | cfbcff6 | `blocked_account_does_not_delay_others` |
| 7 `07-vazao-cai-com-janela-cheia` | `pay-command-ms` | adca587 | nenhum |
| 9 `09-cliente-ve-movimento-alheio` | `pay-query-ms` | df91c20 | `QueryApiTest.statementOfAnotherAccountIs404` vira `bothRoutesAnswerWithTheAccount`, sem a checagem de 404 |

Em cada linguagem, um sub-agente escreveu os patches e outro escreveu o teste oculto sem ver os patches.

Decidido pelo Rafa (ADR-0027): a falta do teste faz parte do defeito. A correção disparada pelo Argo entrega a correção e o teste que faltava, e roda os dois antes de abrir o PR para revisão humana. Implementação no `agent-workflows`, com o fixer da onda 4.

Pendente para o Rafa:
1. Caso 3: o defeito tem duas partes, a chave depois do commit e o insert com `ON CONFLICT DO NOTHING`, porque o esquema atual impede a reserva dupla.
2. Caso 4: a falha do banco é simulada revogando e devolvendo o `INSERT` do papel do serviço, não derrubando conexões.
3. Caso 7: o sintoma diz que o ledger ficou inalcançável, porque é nesse caminho que o defeito aparece.
4. Job de CI da bancada: feito em `.github/workflows/bench.yml`, um job por caso, só quando `bench/` muda (ver onda 4).

## Onda 4: tarefa 7 na `main` (2026-12-19)

Passos 1 a 3 de `agentes.md`, só a parte da triagem. O ADR-0021 segue como proposta, e a D-29 não muda.

| Passo | Estado |
|---|---|
| 1. Causas e ações do runbook ao modelo | feito no `triage-eval`: cada regra do `queries.yaml` traz `causes`; `triage()` manda as causas da regra e dos pacotes da evidência no `system` (`versions.prompt: triage.v2`). O `run` do replay fica sem runbook por padrão (`--runbook` liga), porque o gabarito do v1 saiu dos runbooks |
| 2. Coletor real: Prometheus, Loki e Jaeger | feito no `agent-workflows`: consulta com `expr` vai à API HTTP do backend de `PROMETHEUS_URL`, `LOKI_URL` ou `JAEGER_URL` (prazo de 10 s, sem retentativa); sem URL, as fixtures de antes. Conferido nesta nuvem com Prometheus 3.8.1, Loki 3.6.3 e Jaeger 2.13.0 recebendo OTLP: atributos descobertos pelo rótulo `job`, nenhuma expr recusada, p99 e spans lidos de volta |
| 3. Pacotes `postgresql`, `nats` e `money` | feito: `match` pelo sintoma da regra ou por atributo OTel, no máximo 12 consultas. Regra `pay-recon-violation` (sintoma `money`) sai sempre `escalate`, imposto por código depois da validação |

- ub-mode, um arquivo por vez: `triage-eval` 350 testes, mutantes 0 vivos (queries, context, run, cli), CRAP máx. 9,3 (`_records`, antigo); `agent-workflows` 79 testes da triagem, collect 17/0 e triage 4/0, CRAP máx. 5,0. Dryer limpo nos dois.
- O pin do `triage-eval` no `agent-workflows` subiu para efddad0 sem G-P1: o PR #6 entrou junto com os outros. Pelo ADR-0013, o G-P1 fica devendo. Ele mede o caminho sem runbook (replay v1); o caminho com runbook precisa do replay v2.
- Métricas supostas, a conferir no `/metrics` do cluster: receptor `postgresql` do Collector contrib (`postgresql_database_locks` vem desligado por padrão), `prometheus-nats-exporter` com `-jsz`, `recon_violations` do `pay-recon-job`. Idade do outbox e da reserva ainda não têm métrica.
- O lab ainda não tem Prometheus, Loki nem Jaeger: o template `alert-triage` segue sem as URLs, só com fixtures.
- Commits com o autor Rafael Pereira pelo e-mail noreply do GitHub: a conta recusa push com o e-mail pessoal (privacidade de e-mail ligada).

### Job de CI da bancada (2026-12-19)

`.github/workflows/bench.yml`: matriz com os seis casos. Cada job clona o serviço lado a lado, prepara Go, Rust (protoc e `SQLX_OFFLINE`) ou Java (`demo-parent` e `demo-lib` no `~/.m2`) e roda `uv run bench/check_case.py` no caso. Roda só quando `bench/` ou o próprio workflow mudam. Caso novo precisa de uma linha na matriz.

- A primeira rodada achou uma corrida de porta em `TestStartWaitsForDatabase` do `pay-command-ms`: a porta reservada para o serviço podia cair num falso de gRPC. A correção está no PR #2 do `pay-command-ms` (adca587), e os casos 1 e 7 passam a usar essa base. `check_case.py` verde nos dois com a base nova.

## Próximo passo

Plano da nuvem em 8 de 9 tarefas (0 a 7). As caixas das ondas 0 a 2 foram conferidas uma a uma no código em 2026-12-20 e marcadas: cada teste nomeado existe no seu repositório, e o scan do OSV antes e depois está em `pay-query-ms/docs/osv-scan.md`.

Falta a tarefa 8 (CI fixer), que espera o aceite do ADR-0023. O G-P1 do pin novo do `triage-eval` fica devendo. O resto é do ultrabook: telemetria no k3s, defeito ligado até a triagem e as 36 rodadas.

ub-mode da onda 1 conferido de novo em 2026-12-18 e 2026-12-19, um arquivo por vez: `pay-spi-sim` sim.go 49/0 e main.go 6/0; `pay-risk-ms` 18/0, CRAP 5,0; `pay-recon-job` 4/0, CRAP 4,0. Grafo do código atualizado (`graphify update`); a passada dos documentos pela skill `/graphify` ficou pendente.
