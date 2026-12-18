# deploy/

Workload de pagamentos no k3s, com Kustomize. Plano: [plano-nuvem.md](../docs/plano-nuvem.md), onda 2, tarefa 5. Especificação: [pagamentos.md](../docs/pagamentos.md).

| Pasta | O que sobe |
|---|---|
| `cnpg/` | Operador do CloudNativePG, pelo chart oficial (0.30.0, operador 1.31.0), com os CRDs. Uma vez por cluster. |
| `base/` | Namespace `pay`: NATS com JetStream pelo chart oficial (2.15.3, servidor 2.11.17 como no compose), PostgreSQL 18.7 pelo `Cluster` do CloudNativePG, Job do stream `PAY`, os cinco serviços e o CronJob do `pay-recon-job`. |

## Validar (sem cluster)

```bash
deploy/check.sh   # instala kustomize, kubeconform e helm fixados (sha256) e roda build | kubeconform -strict
```

O build precisa de `--enable-helm` (charts oficiais) e de `--load-restrictor LoadRestrictionsNone`: o `db/roles.sql` e o `events/stream.json` entram nos ConfigMaps direto da fonte, sem cópia. O CI roda o mesmo script.

## Segredos

Nada no Git. `deploy/new-secrets.sh` cria em `deploy/base/secrets/` (pasta ignorada pelo Git) uma senha aleatória para cada arquivo que falta e nunca troca uma que já existe. O `secretGenerator` do `base/kustomization.yaml` monta os Secrets a partir deles:

| Secret | Conteúdo |
|---|---|
| `pg-pay-command`, `pg-pay-ledger`, `pg-pay-query`, `pg-pay-risk`, `pg-pay-spi-sim`, `pg-pay-recon` | senha de cada papel do `db/roles.sql`; o CloudNativePG aplica pelo `managed.roles` |
| `nats-users` | senha de cada usuário do NATS: `nats_admin` (só o Job do stream), `pay_command`, `pay_ledger`, `pay_query` |
| `pay-query-jwt` | `DEMO_JWT_SECRET` do `pay-query-ms` |

Os serviços montam a URL a partir da senha (`$(PGPASSWORD)`, `$(NATS_PASSWORD)`): a senha nunca aparece no manifesto. Trocar uma senha: apagar o arquivo, rodar o script, aplicar de novo e reiniciar os pods que a usam (os nomes dos Secrets não têm hash, porque o `Cluster` os cita por nome).

## Subir no k3s

As imagens são locais e nunca publicadas. Construir na pasta de cada serviço e importar no containerd do k3s:

```bash
docker build -t pay-ledger-ms:local ../pay-ledger-ms        # idem pay-command-ms, pay-spi-sim, pay-risk-ms, pay-recon-job
docker build -f pay-query-ms/Dockerfile -t pay-query-ms:local ..   # contexto: a pasta dos três repositórios Java
docker save pay-ledger-ms:local | sudo k3s ctr images import -
```

Depois, da raiz do `pay-platform`:

```bash
deploy/new-secrets.sh
kustomize build --enable-helm deploy/cnpg | kubectl apply --server-side -f -
kubectl -n cnpg-system rollout status deployment/cnpg-cloudnative-pg
kustomize build --enable-helm --load-restrictor LoadRestrictionsNone deploy/base | kubectl apply -f -
```

`--server-side` no operador: os CRDs passam do limite da anotação do `kubectl apply` comum.

## Contenção

- `pay-query-ms`: egress só para o PostgreSQL, o NATS e o DNS (NetworkPolicy; o k3s aplica por padrão), raiz só leitura com `/tmp` em `emptyDir`, sem escalada de privilégio e com limite de CPU e memória. O usuário `pay_query` do NATS não publica evento.
- Cada serviço publica no NATS só os próprios eventos e usa só o próprio papel no banco.
- Tudo é `ClusterIP`: sem Ingress e sem NodePort.

## Pendências para o Rafa

1. `pay-command-ms` com duas réplicas, como decidido. O código atual (`b18d8c3`) ainda diz "uma réplica só": a fila da saga não usa `FOR UPDATE SKIP LOCKED` e a leitura do SPI é feita para um leitor por ISPB (com dois, um confirma o lote do outro). Até essa mudança entrar no serviço, a segunda réplica é insegura.
2. CronJob do `pay-recon-job` a cada 5 minutos, escolha minha.
3. Limite do `pay-query-ms` em 1 CPU e 768 MiB, escolha minha.
4. Permissões do NATS por usuário escritas pela API do JetStream, sem prova em cluster: o consumidor do `pay-ledger-ms` e o do `pay-query-ms` podem precisar de mais algum assunto `$JS.API.*`.
5. Banco `app`, o padrão do CloudNativePG; uma instância, 1 GiB. JetStream com o PVC padrão do chart (10 GiB).
6. Sem coletor OTLP na base: os serviços Python rodam com `opentelemetry-instrument` e vão reclamar do exportador até a observabilidade entrar.
