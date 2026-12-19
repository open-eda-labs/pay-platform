# pay-platform

Contrato, ambiente local, teste de ponta a ponta, deploy e bancada do workload de pagamentos instantâneos do open-eda-labs. Dados sintéticos; inspirado nos manuais públicos do Pix, sem ligação com o SPI.

| Pasta | O que tem |
|---|---|
| `proto/` | `ledger/v1` (stream bidirecional) e `risk/v1`, com buf |
| `events/` | JSON Schema, exemplos e stream do NATS dos quatro eventos |
| `db/` | Papéis e esquemas do PostgreSQL; as tabelas são de cada serviço |
| `compose.yaml` | PostgreSQL 18, NATS e os serviços, construídos dos clones vizinhos |
| `e2e/` | Teste de ponta a ponta no compose: pagar, consultar, devolver e conferir |
| `bench/ledger-stream/` | Medição do stream do ledger contra gRPC simples; resultado em docs/PROGRESSO.md |
| `docs/` | Especificação, plano, regras de serviço, ambiente da nuvem e progresso |

## Fluxo completo no compose

Precisa dos repositórios dos serviços clonados ao lado deste (`../pay-ledger-ms`, `../pay-command-ms`, `../pay-spi-sim`, `../pay-risk-ms`, `../pay-recon-job`, `../pay-query-ms`, `../demo-parent` e `../demo-lib`).

```bash
export DEMO_JWT_SECRET=$(openssl rand -hex 32)   # segredo do JWT do pay-query-ms, só no shell
docker compose up --detach --wait --build
uv run e2e/test_flow.py                          # cerca de 1 min: espera a janela de 60 s do recon
uv run e2e/test_chaos.py                         # 10 mil pagamentos com queda de cada serviço; CHAOS_N=1000 para calibrar
docker compose down --volumes
bench/ledger-stream/run.sh                       # stream contra gRPC simples no ledger, 3 rodadas com recon (sobe e derruba o compose)
```

O teste abre uma conta com saldo por SQL (não há rota para isso), paga R$ 15,05 (o `pay-spi-sim` liquida e devolve o valor inteiro), confere a leitura, o ledger e o comando, os casos de 409 e 400, e roda `docker compose run --rm pay-recon-job` depois da janela de 60 s: as seis regras precisam dar zero.

O `test_chaos.py` espalha 10 mil pagamentos por 300 s (33/s; finais de valor 00 a 05 do `pay-spi-sim`, com devolução) e, no meio, derruba com `docker compose kill` e religa com `docker compose start`, um por vez: ledger, command, spi-sim, risk, query, nats e postgres. No fim confere o estado final de cada pagamento pelo final do valor (o 02, sem resposta do SPI, fica pendente e nunca vira recusa), o saldo de cada conta e o recon com as seis regras em zero. Leva cerca de 7 min. Roda num compose recém-criado: ele derruba os contêineres.

Plano: [docs/plano-nuvem.md](docs/plano-nuvem.md). Progresso: [docs/PROGRESSO.md](docs/PROGRESSO.md). Regras para agentes: [CLAUDE.md](CLAUDE.md).
