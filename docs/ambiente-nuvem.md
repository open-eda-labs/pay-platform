# Ambiente da sessão na nuvem

Sondagem de 2026-12-14, feita por um sub-agente na sessão da onda 0. Resumo e decisões no fim.

Contêiner Ubuntu 24.04, kernel `6.18.44-fc-v1607`. Só está registrado o que rodou.

## 1. Docker

- Comando: `docker info`.
- Estado inicial: daemon parado. Erro: `failed to connect to the docker API at unix:///var/run/docker.sock ... no such file or directory`.
- Correção: `nohup dockerd > dockerd.log 2>&1 &`. Sobe em poucos segundos. Não precisou de `service docker start` nem de configuração extra.
- Depois: funciona.
  - Cliente e servidor: 29.9.3 (buildx v0.39.0, compose v5.7.1).
  - Storage driver: `overlayfs` (containerd-snapshotter ativo).
  - Cgroup: driver `cgroupfs`, **cgroup v1** (aviso de depreciação do Docker).
  - Rootless: não (roda como root; `Security Options` vazio).

## 2. Versões

| Ferramenta | Versão |
|---|---|
| go | go1.24.7 linux/amd64 |
| rustc / cargo | 1.97.0 / 1.97.0 |
| python3 | 3.13.18 |
| uv | 0.11.32 |
| java | OpenJDK 21.0.13.1 |
| mvn | Apache Maven 3.9.11 |
| node | v22.23.5 |
| psql | 16.15 (cliente) |
| postgres | fora do PATH; existe em `/usr/lib/postgresql/16/bin/postgres` |
| redis-server | 7.0.15 |
| buf | ausente (instalável, ver item 6) |
| kubectl | ausente (baixado, ver item 5) |
| k3d | ausente (baixado, ver item 5) |
| kind | ausente |
| helm | ausente |
| kustomize | ausente (só o embutido no kubectl baixado, v5.7.1) |
| kubeconform | ausente |
| nats-server | ausente (há a imagem `nats:2.11`) |
| nats CLI | ausente (há a imagem `natsio/nats-box:0.18.1`) |

Comando: `command -v <ferramenta>` e `<ferramenta> --version`.

## 3. Imagens Docker

- `docker run --rm postgres:18 postgres --version`: funciona. Puxou a imagem em cerca de 7 s. Saída: `postgres (PostgreSQL) 18.7`.
- `docker run --rm nats:2.11 --version`: funciona. Cerca de 2 s. Saída: `nats-server: v2.11.17`.
- Puxar imagens do Docker Hub e do ghcr.io pelo daemon do host funciona sem ajuste.

## 4. Testcontainers

### Python: funciona

- Comando: `uv run --no-project --with 'testcontainers[postgres]' --with 'psycopg[binary]' python tc_pg.py`.
- Sobe `postgres:18`, roda `select 1` e recebe `(1,)`.
- Tempo: 5,6 s no total; 3,5 s de contêiner.
- Aviso: `testcontainers.postgres is deprecated, use testcontainers.community.postgres instead`.

### Go: funciona

- Módulo `github.com/testcontainers/testcontainers-go/modules/postgres` (v0.45.0) com `pgx/v5`.
- Comando: `go get ...@latest && go mod tidy && go test -v -count=1 ./...`.
- `select 1` retorna 1. `--- PASS: TestSelect1 (4.45s)`.
- Tempo: 53 s no total, quase todo em download de módulos.
- Atenção: a versão mais recente exige Go 1.26. O `go.mod` ficou com `go 1.26.0` e o Go 1.24.7 baixou o toolchain sozinho.

## 5. k3d: falha

- Binários fixados baixados para a pasta temporária da sessão sem problema de proxy:
  - `https://github.com/k3d-io/k3d/releases/download/v5.8.3/k3d-linux-amd64` (k3s padrão v1.31.5-k3s1).
  - `https://dl.k8s.io/release/v1.34.1/bin/linux/amd64/kubectl`.
- `k3d cluster create probe --wait --timeout 180s`: cria o cluster em 24 s.
- `kubectl get nodes`: `k3d-probe-server-0   Ready    control-plane,master`.
- Porém, nenhum pod sobe. Ficam em `ContainerCreating`.

Primeiro erro, na puxada de imagem pelo containerd de dentro do nó:

`tls: failed to verify certificate: x509: certificate signed by unknown authority`

Correção que funcionou: montar o CA do proxy no nó, sem desligar TLS:

`k3d cluster create probe --wait --timeout 180s --volume /root/.ccr/ca-bundle.crt:/etc/ssl/certs/ca-certificates.crt@server:*`

Segundo erro, que bloqueia (runc aninhado no kubelet do k3s):

`OCI runtime create failed: runc create failed: unable to start container process: can't get final child's PID from pipe: EOF: unknown`

Hipótese, não confirmada: runc aninhado sob cgroup v1 nesta VM não funciona. Não foi investigado além disso.

- `k3d cluster delete probe`: funciona.
- Conclusão: o cluster responde à API, mas não roda pods. k3d não serve para testes de Argo nesta sessão.

## 6. buf: funciona via go install

- Comando: `GOBIN=<pasta temporária> go install github.com/bufbuild/buf/cmd/buf@v1.50.0`.
- Tempo: 62 s.
- `buf --version`: `1.50.0`.

## 7. Recursos

- `nproc`: 4.
- `free -g`: 15 GB de RAM, 14 GB livres, sem swap.
- `df -h /`: 252 GB de tamanho, 60 GB livres no início e 57 GB depois da sondagem (imagens mantidas).

## 8. Proxy

- Fora do item 5, nenhum download falhou por proxy: GitHub releases, dl.k8s.io, proxy.golang.org, PyPI, Docker Hub e ghcr.io.
- `/root/.ccr/README.md`: contêineres não alcançam `127.0.0.1:37319` e não confiam no CA do proxy.
- Correção usada no item 5: montar `/root/.ccr/ca-bundle.crt` como bundle de CA do nó. TLS não foi desligado.

## Limpeza

- Cluster `probe` apagado.
- Imagens removidas: `rancher/k3s:v1.31.5-k3s1`, `ghcr.io/k3d-io/k3d-proxy:5.8.3`, `ghcr.io/k3d-io/k3d-tools:5.8.3`, `testcontainers/ryuk:0.14.0` e `testcontainers/ryuk:0.8.1`.
- Imagens mantidas: `postgres:18` e `nats:2.11`.
- Também existem `postgres:18.7`, `nats:2.11.17-alpine` e `natsio/nats-box:0.18.1`. A sondagem não as puxou diretamente, então ficaram.
- Nenhum contêiner restante.
- O `dockerd` continua rodando em background (log em um arquivo temporário).
- Binários `k3d`, `kubectl` e `buf` ficaram em a pasta temporária da sessão.

## 9. Depois da sondagem, na mesma sessão

- `buf` 1.76.0 pelo binário do release: segundos, contra 62 s do `go install`. É o que o `scripts/setup.sh` usa.
- `docker compose up --wait` com PostgreSQL 18.7 e NATS 2.11.17: funciona. `nats stream add --config` pelo `natsio/nats-box`: funciona e repete sem erro.
- `act` v0.2.99 com a imagem `catthehacker/ubuntu:act-24.04`: roda os workflows do Actions nesta máquina. Precisa de:
  - `--network host` e `--env HTTPS_PROXY=$HTTPS_PROXY`;
  - o CA do proxy montado no contêiner: `--container-options -v=/root/.ccr/ca-bundle.crt:/ca.crt:ro` e `--env GIT_SSL_CAINFO=/ca.crt --env NODE_EXTRA_CA_CERTS=/ca.crt --env SSL_CERT_FILE=/ca.crt`;
  - `env -u GH_TOKEN -u GITHUB_TOKEN`: com o token da sessão, o `act` falha ao baixar as actions (`authentication required`).
  - O evento simulado de `push` não tem `repository.clone_url`; o `bufbuild/buf-action` precisa de um evento passado com `-e`.

## Resumo e decisões

| Item | Estado | Consequência |
|---|---|---|
| Docker | funciona, depois de subir o `dockerd` | `scripts/setup.sh` sobe o daemon se ele estiver parado |
| Testcontainers (Python e Go) | funciona | Os testes da onda 1 rodam com banco e NATS reais na sessão |
| testcontainers-go | a última versão exige Go 1.26 | Cada serviço Go fixa a versão do Go no `go.mod`; o `go.yml` lê de lá |
| k3d | o cluster sobe, os pods não (`runc`) | Nada de Kubernetes na nuvem. `deploy/` é validado com `kustomize build` e `kubeconform`; o resto fica no ultrabook |
| `act` | funciona | Prova local dos workflows antes do push |
