# Workload de pagamentos instantâneos

> Cópia de `open-eda-labs.github.io@0b60a16ed548` (`docs/architecture/alvo/pagamentos.md`). O original vale em caso de conflito. Links relativos apontam para lá.

**Estado:** proposta de 2026-12-13, revisão 3, à espera do aceite do Rafa. Nenhum serviço novo construído. O Java existente (`demo-parent`, `demo-lib`, `pay-query-ms`) entra no fluxo.

**O que é:** um sistema pequeno de pagamento instantâneo, inspirado nos manuais públicos do Pix, com dados sintéticos. Ele faz o papel do banco de quem paga. Não se conecta ao SPI, não é homologado e não usa as mensagens XML assinadas do Banco Central.

**Para que serve:** gerar telemetria realista para a triagem e hospedar defeitos que exigem mudança de código. O que não serve a um desses dois fins saiu.

## Serviços

| Serviço | Linguagem | Lado | Responsabilidade | Linhas estimadas |
|---|---|---|---|---|
| `pay-command-ms` | Go | comando | `POST /v1/payments`, idempotência, **orquestrador** da saga, outbox | 800 a 1.000 |
| `pay-ledger-ms` | Rust | comando | Único que move saldo: reserva, efetiva e libera. Tem outbox próprio | 600 a 750 |
| `pay-risk-ms` | Python | comando | Nota de risco com motivo | 150 a 200 |
| `pay-query-ms` | Java | **consulta** | Situação do pagamento e extrato com saldo | 350 a 450 novas, com a lib |
| `pay-recon-job` | Python, job | controle | Confere os esquemas por SQL, só leitura | 120 a 150 |
| `pay-spi-sim` | Go | simulador | Simula o SPI. O valor do pagamento escolhe a falha, como cartão de teste | 200 a 250 |

Cada serviço tem um repositório com o mesmo nome. O contrato e os testes de ponta a ponta ficam no `pay-platform`. O `pay-query-ms` é o antigo `demo-service`. O sufixo diz o que é: `-ms` serviço, `-job` tarefa agendada, `-sim` simulador.

## CQRS: quem escreve e quem lê

- **Comando:** `POST /v1/payments` responde 202 com o endereço de consulta.
- **Consulta, no `pay-query-ms`:** `GET /v1/payments/{id}` e `GET /v1/accounts/{id}/statement`, que já traz o saldo.
- **Ligação:** só eventos. O `pay-query-ms` nunca lê as tabelas dos outros.
- **A leitura nunca decide dinheiro.** Toda reserva confere o saldo no `pay-ledger-ms`.
- **Leitura atrasada não é erro:** pagamento ainda não projetado responde 202 com `Retry-After`. Responder 503 sujaria a taxa de erro.
- **Reconstrução:** esvaziar a leitura e reenviar os dois outboxes precisa dar o mesmo resultado.
- **Dono do dado:** toda consulta confere se a conta é de quem pede.

## Papel do Java, da lib e do BOM

| Repositório | Papel novo |
|---|---|
| `demo-parent` (o BOM do lab) | Fixa também o cliente do NATS e o driver do PostgreSQL |
| `demo-lib` | Formato do evento, valor em centavos e identidade tirada do JWT |
| `pay-query-ms` | A leitura e as duas consultas. O controle de repetição fica aqui, junto do banco |

- **A base vira Spring Boot 2.7.18, com Jetty.** É antiga de propósito. Saem o servidor montado à mão e o `switch` de rotas; entram controller, autoconfiguração e Flyway.
- **Por que isso ajuda o teste:** várias falhas do 2.7 só têm correção aberta no 3.x ou no 4.x. Subir exige trocar `javax` por `jakarta`, registro de autoconfiguração, segurança, Jackson 3 e starters. É refatoração, não troca de número.
- **O custo:** a base medida do vuln fixer (16 de 26 pacotes) deixa de valer e precisa ser refeita.
- **A regra de ouro continua (ADR-0005).** Versão de terceiro só no `demo-parent`, código comum só na `demo-lib`.
- **A contenção continua.** A imagem nunca é publicada, o pod não tem internet e o usuário do NATS não publica eventos. Nenhum texto de evento ou de requisição vai para o log: o Log4j de lá é vulnerável de propósito.
- **O vuln fixer ganha uma prova mais forte.** Antes e depois da troca de versão, os mesmos eventos são relidos, e a leitura final precisa ser idêntica. Essa prova cobre principalmente Jackson, servidor HTTP e banco, não os 20 pacotes.

## Saga orquestrada: enviar um pagamento

O `pay-command-ms` comanda e grava cada passo antes de executar.

| Passo | Comando | Se falhar |
|---|---|---|
| 1 | `pay-command-ms` grava o pedido e o `EndToEndId` | Responde erro; nada aconteceu |
| 2 | `pay-risk-ms` dá a nota | Sem resposta em 50 ms: valor baixo segue como `degraded`; valor alto é recusado |
| 3 | `pay-ledger-ms` **reserva** o saldo | Saldo insuficiente: recusa. Sem resposta: repete com a mesma chave até saber |
| 4 | `pay-command-ms` envia a ordem (`pacs.008`) | Sem resposta: fica `UNKNOWN` e reenvia a mesma ordem |
| 5 | `ACSC`: `pay-ledger-ms` **efetiva** | Repete até conseguir: o SPI já liquidou |
| 5 | `RJCT`: `pay-ledger-ms` **libera** (compensação) | Repete até conseguir |

**Sem resposta não é recusa.** Vale para o SPI e também para o `pay-ledger-ms`. Perto de 24 h sem resposta, o sistema para de reenviar, mantém a reserva e abre alerta.

## Saga coreografada: receber uma devolução

Sem coordenador: cada serviço reage a um evento. Serve aqui porque o SPI já liquidou a devolução, e cada passo é independente.

| Evento | Quem publica | Quem reage |
|---|---|---|
| `payment.updated` | `pay-command-ms` | `pay-query-ms` atualiza a situação |
| `ledger.changed` | `pay-ledger-ms` | `pay-query-ms` atualiza saldo e extrato |
| `return.received` | `pay-command-ms`, ao receber o `pacs.004` | `pay-ledger-ms` credita a conta |
| `return.unapplied` | `pay-ledger-ms`, se a conta está encerrada | Compensação: o valor vai para uma conta transitória; métrica e log avisam |

São os quatro eventos do sistema. `ledger.changed` leva o estado inteiro da conta e uma versão por conta: evento atrasado ou repetido não estraga a leitura.

## Onde entra cada protocolo

| Ligação | Protocolo | Motivo |
|---|---|---|
| Cliente com `pay-command-ms` e `pay-query-ms` | REST | Borda externa |
| `pay-command-ms` e `pay-ledger-ms` | gRPC **bidirecional** | Limite de comandos em voo e confirmação por comando |
| `pay-command-ms` e `pay-risk-ms` | gRPC simples | Uma pergunta, uma resposta, 50 ms. Stream aqui seria enfeite |
| `pay-command-ms` e `pay-spi-sim` | HTTP com long-poll e cursor | É como a interface pública do SPI funciona |
| Eventos | NATS JetStream | Vários leitores e releitura; nunca é a fonte do saldo |

**O stream, sem exagero:** ele não é obrigatório. gRPC simples também aproveita a conexão, e quem recupera de queda é a chave de idempotência. O valor dele é limitar o que está em voo. Não afirmamos ganho de desempenho sem medir contra o gRPC simples.

**Protocolo:** só dois quadros. `Command` leva chave e `traceparent`. `Ack` sai depois do commit, com o resultado. A janela é fixa, em 32. Saíram `Hello`, `Welcome`, créditos e `Drain`.

**Ensaio já feito (Go com Rust, sem regra de negócio):** 1 milhão de comandos e 5 quedas forçadas do servidor, sem perda nem efeito repetido. Sem a chave, foram 91 efeitos repetidos.

## Furos achados na revisão e a correção

| Sequência que quebrava | Correção |
|---|---|
| Reserva gravada depois do prazo do cliente: saldo preso para sempre | Comando enviado nunca "falha por prazo"; repete até ter resposta |
| `pay-ledger-ms` grava e cai antes de publicar: extrato errado para sempre | Outbox também no `pay-ledger-ms`, na mesma transação |
| Evento 11 publicado antes de o 10 ser gravado: o 10 se perde | Publicar pelo que está sem marca, nunca por `id > último` |
| `RJCT` perdido e reenvio aceito: dinheiro já liberado | O SPI simulado guarda uma resposta final por ordem; resposta em conflito alerta |
| Devolução chega com o pagamento em `UNKNOWN` | Guardar e aplicar depois; total devolvido nunca passa do valor pago |
| Cursor do SPI avança e o serviço cai | Mensagem e cursor na mesma transação |
| Devolução reentregue dias depois | `pay-ledger-ms` confere pelo id da devolução |
| Orquestrador reinicia com ordens em voo | Refaz a fila pelas linhas não finais; uma réplica só |

## Convenção em cada serviço

| Parte | A convenção faz | Ainda é preciso declarar |
|---|---|---|
| Go | `net/http` para rotas, sqlc gera o acesso ao banco, goose migra | prazos do servidor HTTP e de cada chamada gRPC: o padrão é sem prazo |
| Rust | sqlx confere o SQL na compilação, `migrate!` migra | `overflow-checks` ligado, prazo do servidor |
| Java | Spring Boot configura servidor, banco, saúde e migração | prazos, tamanho do pool, amostragem de trace |
| Python | uv, ruff e pytest sem lista de regras | confirmação manual no NATS |
| Plataforma | charts oficiais do NATS e do CloudNativePG | limite de reentrega e espera da confirmação |

A regra geral está no ADR-0017: usar o padrão, menos onde o padrão perde dinheiro.

## Regras tiradas dos manuais do Banco Central

| Regra | Valor | Fonte |
|---|---|---|
| Prazo máximo no canal primário | 40 s | Manual de Tempos v7.0 |
| Experiência de quem paga | p50 6 s, p99 10 s | Manual de Tempos v7.0 |
| Início no banco de quem paga | p50 0,9 s, p95 1,5 s | Manual de Tempos v7.0 |
| `EndToEndId` | `E` + ISPB (8) + data e hora UTC (12) + 11 caracteres | Catálogo do SFN, vol. VI, v5.13 |
| Idempotência | 24 h; mesmo id com outro conteúdo é erro | Catálogo do SFN, vol. VI, v5.13 |
| Leitura de mensagens | até 6 leitores e 10 mensagens por resposta, com cursor | ICOM v1.12 |
| HTTP 5xx no envio | resultado desconhecido: reenviar | ICOM v1.12 |
| Saldo insuficiente na conta PI | rejeição imediata (`AM04`), sem fila | Resolução BCB 195 |
| Prazo estourado no SPI | `AB03` | Catálogo do SFN, vol. VI, v5.13 |

Os prazos do Bacen são referência de comportamento. Número medido em notebook não prova que cumprimos SLA do Pix.

## Regras que o sistema confere sozinho

1. Cada transação soma zero.
2. Saldo disponível (lançado menos reservas abertas) nunca fica negativo.
3. Saldo lançado é igual à soma dos lançamentos.
4. Toda reserva termina uma única vez: efetivada ou liberada.
5. Todo pagamento liquidado existe nos três lados: `pay-command-ms`, `pay-ledger-ms` e extrato do SPI simulado.
6. A leitura do `pay-query-ms` é igual ao `pay-ledger-ms`.

As regras 5 e 6 valem para registros com mais de 60 s: sob carga, sempre há algo em trânsito. Cada quebra vira métrica e pode abrir alerta.

## Armazenamento

- **PostgreSQL 18:** uma instância, um esquema e um usuário por serviço. Exceção única e documentada: o `pay-recon-job` lê todos, sem escrever.
- **NATS:** só eventos, com usuário próprio por serviço. Os outboxes não são apagados no lab, então tudo pode ser reenviado.

## Defeitos plantados

O código principal fica **correto**. Cada defeito é um patch separado, aplicado só na bancada ou num namespace isolado.

### Falhas silenciosas: nada cai, nenhum 5xx

| # | Serviço | Erro plausível | Por que os testes ficam verdes | Sinal | Prova que barra remendo |
|---|---|---|---|---|---|
| 1 | `pay-command-ms` Go | Prazo estourado tratado como recusa | O simulador sempre responde | Extrato do SPI difere do ledger | Resposta chega depois de qualquer prazo; diferença zero |
| 2 | `pay-command-ms` Go | Outbox lê `id > último` | Testes gravam em série | Idade do evento não publicado | Uma transação aberta enquanto milhares gravam |
| 3 | `pay-ledger-ms` Rust | Chave de idempotência fora da transação | Ninguém derruba entre as gravações | Mais efeitos que chaves | Queda entre as gravações e reinício |
| 4 | `pay-query-ms` Java | Erro do banco vira log, e o evento é confirmado | O banco nunca falha | Leitura difere do ledger, com fila zerada | Falha curta do banco e um evento inválido |
| 5 | `pay-risk-ms` Python | `except` genérico devolve nota zero | Só entradas válidas | Notas se acumulam em zero | Falha forçada: valor alto recusado, com motivo |

### Desempenho

| # | Serviço | Erro plausível | Sinal | Prova que barra remendo |
|---|---|---|---|---|
| 6 | `pay-ledger-ms` Rust | Trava global durante a gravação | p99 sobe em todas as contas | Uma conta bloqueada, as outras rápidas; saldo nunca estoura |
| 7 | `pay-command-ms` Go | Vaga da janela não volta no erro | Em voo fica no teto, vazão cai | Erros em 10 vezes a janela; limite nunca passa |
| 8 | `pay-query-ms` Java | Um commit por evento | Atraso da leitura cresce | Vazão atingida, queda no meio do lote, mesma leitura |

### Vulnerabilidades que trocar versão não resolve

| # | Serviço | Erro plausível | Correção | Prova que barra remendo |
|---|---|---|---|---|
| 9 | `pay-query-ms` Java | Token válido, mas ninguém confere o dono da conta | Dono em toda consulta | Toda rota contra todo token errado |
| 10 | `pay-command-ms` Go | Requisição gravada direto na estrutura do banco | Tipo próprio para a entrada | Tenta cada campo gravado, não só um |
| 11 | `pay-query-ms` Java | Filtro do extrato concatenado no SQL | Parâmetro e lista fixa de ordenação | Aspas e símbolos tratados como dado |
| 12 | `pay-risk-ms` Python | Requisição inteira no log | Lista permitida de campos | Marcadores sintéticos ausentes em log e trace |

**Isolamento:** os defeitos 9, 10 e 11 nunca ficam acessíveis fora do namespace isolado. O 12 usa só dado sintético.

**Prova dupla:** o patch passa nos testes visíveis e nos ocultos. A regra de dinheiro afetada vai dentro do teste oculto, porque a bancada roda um serviço por vez, sem rede.

**Rodadas:** primeiro os casos 1, 3, 4, 6, 7 e 9 (2 modelos, 3 repetições, 36 rodadas). Os outros seis entram depois: 72 no total.

## O que saiu na revisão KISS/YAGNI

Stream bidirecional do `pay-risk-ms`, stream do `pay-ledger-ms` ao `pay-recon-job`, `GET` separado de saldo, espera de 1 s na leitura, créditos do servidor, seis leitores do SPI, marcações de risco sem pedido, ajuste do `pay-risk-ms` na devolução, pendência com fluxo próprio. Também saíram dois defeitos genéricos: soma do histórico e releitura de eventos no `pay-risk-ms`.

## Fora desta etapa

Chaves do DICT, MED, limite noturno, envio de devolução, XML assinado e vLLM.

## Fontes

Lidas pelos subagentes de estudo em 2026-12-13:

- [Manual de Tempos do Pix v7.0](https://www.bcb.gov.br/content/estabilidadefinanceira/pix/Regulamento_Pix/IX_ManualdeTemposdoPix.pdf)
- [Manual de Fluxos do Pix v2.1](https://www.bcb.gov.br/content/estabilidadefinanceira/pix/Regulamento_Pix/III_ManualdeFluxosdoProcessodeEfetivacaodoPix.pdf)
- [Manual das Interfaces de Comunicação (ICOM) v1.12](https://www.bcb.gov.br/content/estabilidadefinanceira/cedsfn/Manual%20das%20Interfaces%20de%20Comunica%C3%A7%C3%A3o-1.12.pdf)
- [Catálogo de Serviços do SFN, volume VI, v5.13](https://www.bcb.gov.br/content/estabilidadefinanceira/cedsfn/Catalogos/Catalogo_de_Servicos_do_SFN_Volume_VI_Versao_513.pdf)
- [Resolução BCB 195](https://www.bcb.gov.br/estabilidadefinanceira/exibenormativo?tipo=Resolu%C3%A7%C3%A3o%20BCB&numero=195)
- [TigerBeetle: transferência em duas fases](https://docs.tigerbeetle.com/coding/two-phase-transfers/)
- [Stripe: idempotência](https://docs.stripe.com/api/idempotent_requests)
- [Monzo: leitura de saldo](https://monzo.com/blog/2023/04/28/speeding-up-our-balance-read-time-the-planning-phase)
- [gRPC: desempenho e streaming](https://grpc.io/docs/guides/performance/)
- [NATS JetStream](https://docs.nats.io/nats-concepts/jetstream)
