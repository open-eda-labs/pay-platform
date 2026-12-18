# pay-platform

Contrato, ambiente local, teste de ponta a ponta, deploy e bancada do workload de pagamentos do open-eda-labs. Especificação em [docs/pagamentos.md](docs/pagamentos.md); plano das ondas em [docs/plano-nuvem.md](docs/plano-nuvem.md); estado em [docs/PROGRESSO.md](docs/PROGRESSO.md). Leia os três antes de propor qualquer coisa.

## Regra de convenção (ADR-0017)

Vale para todo código e toda configuração escritos por IA na org.

1. Antes de escrever código ou configuração, diga qual recurso do framework, da biblioteca padrão ou da plataforma já faz isso, e use-o.
2. Não escreva à mão rota, pool, leitura de configuração, migração, verificação de saúde, exportação de telemetria, mapeamento de linha ou manifesto que a ferramenta da stack já entrega.
3. Não repita valor padrão. Cada ajuste explícito leva um motivo de uma linha.
4. Siga a estrutura de pastas, os nomes e os plugins padrão da stack.
5. Nada de wrapper, classe base ou opção sem um segundo uso real.
6. **Exceção, sempre explícita:** prazo, retentativa, confirmação de mensagem, tamanho de pool, limite de transação, chave de idempotência, arredondamento, estouro de inteiro, autenticação, TLS e amostragem de trace.
7. Retentativa e confirmação automáticas são proibidas em caminho que move dinheiro.
8. Desvio só por segurança, dinheiro ou medição. Deixe o comentário `deviation: <convenção>, <motivo ou medida>`.
9. Na revisão, pergunte de cada linha de configuração e de cada classe de infraestrutura: "o que quebra se eu apagar?". Se a resposta for "nada", apague.
10. Versão antiga no `demo-parent`, na `demo-lib` e no `pay-query-ms` (antigo `demo-service`) é intencional. Não atualize sem pedido.

## Limites do lab

- Dinheiro é inteiro em centavos. Prazo estourado nunca vira recusa.
- O código principal fica correto. Defeito plantado só existe em `bench/cases/`.
- Só dados sintéticos. Nenhum nome ou dado de empresa real. Nenhum segredo em arquivo, commit ou log.
- O agente nunca faz merge, rebase ou force-push, e não publica tag, release, pacote ou imagem. Escrita só como branch e PR em rascunho.
- Contrato (`proto/`, `events/`) só muda por PR aqui. Mudança que quebra exige decisão do Rafa; o CI roda `buf breaking`.

## Comandos

```bash
scripts/setup.sh                       # buf e uv fixados, dockerd, imagens
buf lint && buf format --diff --exit-code
uv run scripts/check_events.py         # esquemas e exemplos dos eventos
docker compose up --detach --wait postgres nats && docker compose run --rm nats-init
scripts/check_db.sh                    # isolamento dos papéis do banco
# fluxo completo (clones dos serviços lado a lado; segredo só no shell):
export DEMO_JWT_SECRET=$(openssl rand -hex 32) && docker compose up --detach --wait --build
uv run e2e/test_flow.py                # pagar, consultar, devolver, 409, 400 e recon sem diferença
uv run e2e/test_chaos.py               # 10 mil pagamentos, queda de cada serviço, recon sem diferença (CHAOS_N=1000 calibra)
docker compose down --volumes
bench/ledger-stream/run.sh             # stream contra gRPC simples, 3 rodadas com recon (ROUNDS e N calibram; sobe e derruba o compose)
```
