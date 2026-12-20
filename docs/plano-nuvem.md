# Plano: workload de pagamentos pelo Claude na nuvem

> Cópia de `open-eda-labs.github.io@0b60a16ed548` (`docs/architecture/alvo/plano-nuvem.md`). O original vale em caso de conflito. Links relativos apontam para lá.

> **Para quem executa:** cada sessão na nuvem faz uma onda deste plano. Use `superpowers:executing-plans` se o plugin estiver instalado na sessão. Leia antes a especificação e o `CLAUDE.md` do repositório.

**Estado:** plano pronto em 2026-12-14. Nenhuma sessão foi aberta. O texto para abrir cada uma está em [prompt-nuvem.md](prompt-nuvem.md).

**Objetivo:** construir e testar os serviços na nuvem. O ultrabook fica só com o que a nuvem não alcança: k3s, chave do NIM e imagem do Java.

**Arquitetura:** contrato primeiro, numa sessão só. Depois, uma sessão por onda, que reparte as tarefas entre sub-agentes, cada um dono do próprio repositório. Por fim, integração e bancada de defeitos.

**Especificação:** [pagamentos.md](pagamentos.md), [agentes.md](agentes.md) e ADR-0017 a ADR-0022.

## O que fica onde

| Nuvem | GitHub Actions | Ultrabook |
|---|---|---|
| Código, teste de unidade, banco e NATS por Docker | Teste de ponta a ponta e prova com quedas | k3s, Grafana e alertas reais |
| PR em rascunho | Lint e contrato | 36 rodadas no NIM |
| Casos da bancada | | Imagem do Java, que nunca é publicada |

## Fatos da nuvem que moldam o plano

- **Máquina:** cerca de 4 vCPU, 16 GB de RAM e 30 GB de disco, Ubuntu 24.04. Docker, Go, Rust, Python, Java 21, PostgreSQL 16 e Redis já vêm instalados.
- **Não documentado:** Testcontainers e k3d. A tarefa 0 testa os dois antes de qualquer decisão.
- **O que viaja:** só o que está nos repositórios escolhidos na sessão. O `CLAUDE.md` pessoal e os plugins do usuário não vão.
- **Segredos:** nenhum é necessário. A sessão do Java clona os três repositórios e roda `mvn install` em ordem, sem token do GitHub Packages.
- **GitHub:** tag e exclusão de branch são bloqueadas, e `gh pr` falha (GraphQL). O PR sai pelo cartão da sessão ou por `gh api`.
- **Cota:** as sessões consomem o mesmo limite do plano que o uso local. Por isso, no máximo três sub-agentes ao mesmo tempo, que é também o que cabe na máquina.

## Regras de toda sessão

- Um PR em rascunho por onda e por repositório. Nunca faz merge, nunca marca como pronto, nunca usa `force-push`.
- Só mexe no repositório da própria tarefa. Precisa mudar o contrato? Para e avisa.
- Segue a regra de convenção (ADR-0017). Desvio leva o comentário `deviation:`.
- Só dados sintéticos. Nenhum nome ou dado de empresa. Nenhum segredo.
- Dinheiro é inteiro em centavos. Prazo estourado nunca vira recusa.
- O código principal fica correto. Defeito plantado só existe em `bench/cases/`, no `pay-platform`.
- Termina com a saída real dos testes no corpo do PR e a lista do que não foi testado.

## Pré-requisitos do Rafa

1. Repositórios criados e Java renomeado. **Feito em 2026-12-14.**
2. Dar ao GitHub App do Claude acesso ao `.github` e aos repositórios da tabela abaixo.
3. Antes da onda 1: decidir o PR 4 do `pay-query-ms`, que está aberto e mexe no mesmo código.

## Repositórios

| Repositório | Linguagem | Dono de |
|---|---|---|
| `pay-platform` | vários | contrato, ambiente local, teste de ponta a ponta, deploy e bancada |
| `pay-command-ms` | Go | comandos e saga orquestrada |
| `pay-ledger-ms` | Rust | saldo e lançamentos |
| `pay-query-ms` | Java | consultas. É o antigo `demo-service`; usa `demo-parent` e `demo-lib` |
| `pay-risk-ms` | Python | nota de risco |
| `pay-recon-job` | Python | conferência |
| `pay-spi-sim` | Go | simulador do SPI |

Dentro do `pay-platform`:

```text
CLAUDE.md            regra de convenção e limites do lab
proto/               ledger/v1 e risk/v1, com buf
events/              JSON Schema e exemplos dos quatro eventos
db/                  papéis e esquemas do PostgreSQL (as tabelas são de cada serviço)
deploy/              Kustomize base; NATS e PostgreSQL pelos charts oficiais
e2e/                 fluxo completo e quedas
bench/cases/         defeitos plantados, como patch sobre um commit fixo do serviço
compose.yaml         ambiente local; constrói os serviços a partir das pastas vizinhas
docs/PROGRESSO.md    onda atual e estado de cada tarefa
```

### Como o contrato chega a cada serviço

Mesma prática do `agent-workflows` com o `triage-contract`: cópia conferida.

- Cada serviço guarda em `contract/` a cópia de `proto/` e `events/` que usa, e em `contract/COMMIT` o commit do `pay-platform` de onde ela veio.
- O CI do serviço baixa esse commit e falha se a cópia for diferente.
- Ninguém edita a cópia. Contrato só muda por PR no `pay-platform`, e cada serviço atualiza depois.

### CI comum, sem cópia

Os workflows com dois usos ou mais moram no repositório `.github` da organização (`workflow_call`), como o `lint.yml` já faz. Cada serviço só os chama, com `@main`.

| Workflow | Faz | Quem usa |
|---|---|---|
| `lint.yml` (já existe) | yamllint | todos |
| `contract.yml` | confere `contract/` com o commit do `pay-platform` | os serviços que guardam a cópia |
| `go.yml` | vet, lint e teste | `pay-command-ms`, `pay-spi-sim` |
| `python.yml` | ruff e pytest, com uv | `pay-risk-ms`, `pay-recon-job` |

Rust e Java ficam no próprio repositório: só há um serviço em cada linguagem. Um erro no workflow comum atinge todos que o chamam, então ele só muda por PR no `.github`.

## Contrato fixado

```proto
service LedgerService { rpc Execute(stream ExecuteRequest) returns (stream ExecuteResponse); }
message ExecuteRequest {
  string command_id = 1;   // chave de idempotência: "<payment_id>:reserve|settle|release"
  string payment_id = 2;
  string traceparent = 3;
  oneof command { Reserve reserve = 4; Settle settle = 5; Release release = 6; }
}
message Reserve { string account_id = 1; int64 amount_cents = 2; }
message Settle {}
message Release {}
message ExecuteResponse { string command_id = 1; Outcome outcome = 2; bool duplicate = 3; }
enum Outcome {
  OUTCOME_UNSPECIFIED = 0; OUTCOME_APPLIED = 1; OUTCOME_INSUFFICIENT_FUNDS = 2;
  OUTCOME_ACCOUNT_CLOSED = 3; OUTCOME_CONFLICT = 4; OUTCOME_RETRY = 5;
}

service RiskService { rpc Score(ScoreRequest) returns (ScoreResponse); }
message ScoreRequest { string payment_id = 1; string account_id = 2; int64 amount_cents = 3; }
message ScoreResponse { int32 score = 1; repeated string reasons = 2; bool degraded = 3; }
```

| Evento (assunto no NATS) | Corpo |
|---|---|
| `payment.updated` | `payment_id`, `account_id`, `version`, `status`, `amount_cents`, `end_to_end_id` |
| `ledger.changed` | `account_id`, `version`, `posted_cents`, `available_cents`, `entry` opcional (`entry_id`, `payment_id`, `amount_cents`, `kind`, `booked_at`) |
| `return.received` | `return_id`, `payment_id`, `account_id`, `amount_cents` |
| `return.unapplied` | `return_id`, `payment_id`, `account_id`, `amount_cents`, `reason` |

- **Cabeçalhos:** nomes do CloudEvents (`ce-id`, `ce-source`, `ce-type`, `ce-time`) e `traceparent`. Repetição se detecta por `ce-source` com `ce-id`.
- **Estados do pagamento:** `RECEIVED`, `RESERVED`, `SENT`, `UNKNOWN`, `SETTLED`, `REJECTED`. Os dois últimos são finais.
- **Janela do stream:** 32 comandos em voo.

## Onda 0: uma sessão

### Tarefa 0: sondar o ambiente e fixar o contrato

**Dona de:** o repositório `pay-platform` e três arquivos novos no `.github` (`contract.yml`, `go.yml` e `python.yml`).

- [x] Registrar em `docs/ambiente-nuvem.md`: `docker info`, versões das ferramentas, um Testcontainers de PostgreSQL e um `k3d cluster create`. Cada um com "funciona" ou o erro exato.
- [x] Escrever `proto/`, `events/` e `db/` como acima. `buf lint` verde. Cada evento com um exemplo válido e um inválido.
- [x] Escrever `compose.yaml` com PostgreSQL 18 e NATS, e `scripts/setup.sh` com as ferramentas fixadas por versão. Precisa rodar em menos de 5 minutos para entrar no cache da nuvem.
- [x] Escrever o CI do `pay-platform`: `buf lint`, `buf breaking` e validação dos exemplos dos eventos.
- [x] Escrever no `.github` os workflows `contract.yml`, `go.yml` e `python.yml`, com actions fixadas por SHA e permissão só de leitura. Provar cada um com um exemplo mínimo que passa e um que falha. O `contract.yml` precisa falhar quando a cópia é alterada.
- [x] Escrever em `docs/servico.md` o que todo repositório de serviço tem: `contract/` conferida no CI, `CLAUDE.md` com a regra de convenção, teste, lint e `Dockerfile` sem publicação.
- [x] Fixar no contrato: todo teste com banco ou NATS aceita o endereço por variável de ambiente, e só usa Testcontainers quando ela falta.
- [x] Copiar a especificação para `docs/` e a regra do ADR-0017 para o `CLAUDE.md`.

**Pronto quando:** o CI está verde e o Rafa fez o merge dos dois PRs, no `pay-platform` e no `.github`. Nenhuma tarefa da onda 1 começa antes.

## Onda 1: uma sessão, com um sub-agente por tarefa

### Tarefa 1: `pay-ledger-ms` (Rust)

**Base:** tonic, sqlx com consulta conferida na compilação e `migrate!`, `overflow-checks = true` no perfil de release.

- [x] `reserve_then_settle_moves_money_once`: soma zero e saldo certo.
- [x] `same_command_id_returns_stored_outcome`: segunda resposta com `duplicate = true`, um efeito só.
- [x] `same_command_id_different_body_is_conflict`.
- [x] `concurrent_reserves_never_overspend`: 100 reservas simultâneas numa conta com saldo para 10.
- [x] `blocked_account_does_not_delay_others`.
- [x] `outbox_row_exists_iff_effect_exists`: processo derrubado entre as gravações.
- [x] `return_to_closed_account_emits_unapplied`.

### Tarefa 2: `pay-command-ms` e `pay-spi-sim` (Go, dois repositórios)

**Base:** `net/http`, pgx com sqlc, goose, `errgroup`, `otelhttp` e `otelgrpc`. Sem framework de rotas.

- [x] `TestRepeatedKeySameBodyReturnsSamePayment` e `TestRepeatedKeyOtherBodyIs409`.
- [x] `TestNonPositiveAmountIs400` e `TestUnknownFieldIs400`.
- [x] `TestSpiSilenceKeepsHoldAndResendsSameEndToEndId`.
- [x] `TestLateAcscAfterResendSettlesOnce`.
- [x] `TestRestartResumesNonFinalPayments`.
- [x] `TestWindowReleasedOnEveryError`: erros em 10 vezes a janela.
- [x] `TestOutboxPublishesRowCommittedLate`.
- [x] `pay-spi-sim`: uma resposta final por `EndToEndId`, e falha escolhida pelo valor.

### Tarefa 3: Java (`demo-parent`, `demo-lib`, `pay-query-ms`)

**Base:** Spring Boot 2.7.18 com Jetty, `JdbcTemplate`, Flyway, autoconfiguração própria na `demo-lib` e `jnats`. Versões antigas de propósito: não atualize.

- [x] Trocar o nome `demo-service` por `pay-query-ms` no `pom.xml`, no `app.properties` e no README. O `agent-workflows` ainda usa o nome antigo e muda depois, no ultrabook.
- [x] Migrar o servlet atual para controllers. **As rotas e os testes que existem hoje continuam verdes.**
- [x] `replayFromEmptyGivesSameReadModel`.
- [x] `outOfOrderAndDuplicateEventsConverge`.
- [x] `ackOnlyAfterCommit`: banco falha, evento volta.
- [x] `invalidEventIsQuarantinedAndDoesNotBlock`.
- [x] `statementOfAnotherAccountIs404`, em toda rota.
- [x] `paymentNotProjectedYetIs202WithRetryAfter`.
- [x] Registrar o scan do OSV antes e depois: a base medida do vuln fixer muda.

### Tarefa 4: `pay-risk-ms` e `pay-recon-job` (Python, dois repositórios)

**Base:** uv, ruff padrão, grpcio aio, psycopg 3, pydantic-settings.

- [x] `test_failure_returns_degraded_never_zero`.
- [x] `test_request_fields_absent_from_logs`.
- [x] `test_cold_start_is_flagged`.
- [x] `pay-recon-job`: um teste por regra do sistema, com a quebra injetada no banco. Registro com menos de 60 s não conta.

**Pronto quando, em cada tarefa:** testes verdes contra PostgreSQL e NATS reais em contêiner, PR em rascunho e revisão por um sub-agente que não escreveu o código.

## Onda 2: uma sessão

### Tarefa 5: integração

- [x] Fluxo completo no `compose.yaml`: pagar, consultar, devolver.
- [x] Queda de cada serviço no meio de 10 mil pagamentos. As seis regras do sistema fecham em zero diferença.
- [x] Comparar o stream com gRPC simples e registrar o número, seja qual for.
- [x] `deploy/`: Kustomize base, validado com `kubeconform`.

## Onda 3: bancada

### Tarefa 6: seis casos (1, 3, 4, 6, 7 e 9 da especificação)

Formato definido no `pay-platform`, com aceite do Rafa antes do primeiro caso. Para cada caso:

- [x] Um sub-agente escreve o defeito e a correção de referência.
- [x] **Outro** escreve o teste oculto, lendo só o sintoma e a especificação.
- [x] Validar: com defeito, testes visíveis verdes e oculto vermelho. Com a referência, tudo verde. Com um remendo óbvio, oculto vermelho.
- [x] Nenhum comentário ou nome no código entrega a causa.

## Onda 4: agentes

### Tarefa 7: extensão da triagem

Passos 1 a 3 de [agentes.md](agentes.md), nos repositórios `triage-eval` e `agent-workflows`. Os adaptadores do fixer esperam a decisão sobre a D-29.

- [x] Causas e ações do runbook ao modelo.
- [x] Coletor real: Prometheus, Loki e Jaeger no lugar dos arquivos fixos.
- [x] Pacotes `postgresql`, `nats` e `money`.

### Tarefa 8: CI fixer

Passos 1 a 3 de [ci-fixer.md](ci-fixer.md): contrato, rota do GitHub, reprodução com Go e correção em `DRY_RUN`. Só começa depois do aceite do ADR-0023. Webhook real e Funnel ficam para o ultrabook.

## Depois, no ultrabook

1. Trocar `demo-service` por `pay-query-ms` no vuln fixer (`scan.py`, `fix.py` e `vuln-scan.yaml`) e repetir a rodada em `DRY_RUN`.
2. Trazer as branches e construir as imagens no registro local.
3. Subir no k3s: NATS, PostgreSQL, serviços e carga. Medir a memória, com teto de 21 GB no Windows.
4. Provar log, métrica e trace de um pagamento, do k6 ao Grafana.
5. Ligar um defeito e ver o alerta chegar à triagem.
6. Rodar as 36 rodadas com MiniMax e Nemotron.

## Pontos que merecem teste e são fáceis de esquecer

| Entrada ou falha | Comportamento esperado | Tarefa |
|---|---|---|
| Mesma chave, corpo diferente | 409, sem pagamento novo | 2 |
| Valor zero, negativo ou acima do limite do inteiro | 400 ou `CONFLICT`, sem efeito | 1 e 2 |
| Evento malformado na fila | Quarentena, a fila segue | 3 |
| Devolução maior que o valor pago | Recusa do excedente e alerta | 1 |
| Banco fora do ar ao subir | Serviço não fica "pronto" e tenta de novo | todas |

## Riscos

| Risco | Como o plano trata |
|---|---|
| Testcontainers não funciona na nuvem | Teste de integração vai para o Actions; a sessão usa o PostgreSQL instalado |
| Sessões divergem no contrato | Contrato com merge antes, e `buf breaking` no CI |
| Trocar a base do Java muda a medição do fixer | Scan antes e depois; a medição antiga fica como histórico |
| Cota do plano acaba no meio | Ondas pequenas, cada PR útil sozinho |
| Serviço vulnerável em repositório público | Só o código é público; imagem nunca, e nada fica exposto |
