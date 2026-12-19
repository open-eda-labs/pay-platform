# Eventos

Quatro eventos, um assunto do NATS cada, todos no stream `PAY` ([stream.json](stream.json)).

| Assunto | Quem publica | Esquema |
|---|---|---|
| `payment.updated` | `pay-command-ms` | [schema.yaml](payment.updated/schema.yaml) |
| `ledger.changed` | `pay-ledger-ms` | [schema.yaml](ledger.changed/schema.yaml) |
| `return.received` | `pay-command-ms` | [schema.yaml](return.received/schema.yaml) |
| `return.unapplied` | `pay-ledger-ms` | [schema.yaml](return.unapplied/schema.yaml) |

- O corpo é JSON, validado pelo esquema da pasta. Os esquemas são JSON Schema 2020-12 escritos em YAML, cada um num arquivo só, sem referência externa.
- Os cabeçalhos do NATS seguem [headers/schema.yaml](headers/schema.yaml): `ce-id`, `ce-source`, `ce-type`, `ce-time` e `traceparent`. Repetição se detecta pelo par `ce-source` e `ce-id`. O `ce-id` é o id da linha do outbox: o mesmo em todo reenvio, inclusive na reconstrução. São só os nomes do CloudEvents, sem `ce-specversion`.
- Dinheiro é inteiro em centavos. `version` cresce 1 a cada mudança do agregado; quem lê descarta versão menor ou igual à que já tem. Em `ledger.changed`, `available_cents` nunca passa de `posted_cents`; o esquema não consegue conferir isso, o consumidor confere.
- Cada pasta tem `valid.yaml`, que passa, e `invalid.yaml`, uma lista de casos que o esquema recusa. `uv run scripts/check_events.py` confere os dois.
- `stream.json` é o formato do `nats stream add --config`. Só leva nome, assuntos e `num_replicas`, que a CLI exige; o resto é o padrão do JetStream. Cada serviço declara o próprio consumidor, com confirmação manual, `max_deliver` e `ack_wait` explícitos (ADR-0017, item 6).
- O NATS do compose não tem autenticação. Usuário por serviço, e o `pay-query-ms` sem permissão de publicar, entram em `deploy/` (onda 2).
