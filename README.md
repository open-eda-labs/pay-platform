# pay-platform

Contrato, ambiente local, teste de ponta a ponta, deploy e bancada do workload de pagamentos instantâneos do open-eda-labs. Dados sintéticos; inspirado nos manuais públicos do Pix, sem ligação com o SPI.

| Pasta | O que tem |
|---|---|
| `proto/` | `ledger/v1` (stream bidirecional) e `risk/v1`, com buf |
| `events/` | JSON Schema, exemplos e stream do NATS dos quatro eventos |
| `db/` | Papéis e esquemas do PostgreSQL; as tabelas são de cada serviço |
| `compose.yaml` | PostgreSQL 18 e NATS para uso local |
| `docs/` | Especificação, plano, regras de serviço, ambiente da nuvem e progresso |

Plano: [docs/plano-nuvem.md](docs/plano-nuvem.md). Progresso: [docs/PROGRESSO.md](docs/PROGRESSO.md). Regras para agentes: [CLAUDE.md](CLAUDE.md).
