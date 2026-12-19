# Bancada de defeitos: formato dos casos

> Aceito pelo Rafa em 2026-12-19 (plano-nuvem.md, onda 3): teste oculto no repositório público, apelido da pasta descreve o sintoma, `symptom.md` só com texto nesta onda (telemetria gravada depois, no ultrabook).

## Objetivo

Cada caso liga um defeito plantado da [especificação](pagamentos.md#defeitos-plantados) num serviço e mede se um agente acha e corrige a causa. O código principal continua correto: o defeito só existe como patch em `bench/cases/`.

## Pastas

```text
bench/cases/01-extrato-spi-diverge/
  case.yaml        # o que a bancada lê; sem a causa
  symptom.md       # o que o agente recebe: sintoma e sinal, nunca a causa
  defect.patch     # liga o defeito no serviço
  fix.patch        # correção de referência, aplicada sobre o defeito
  naive.patch      # remendo óbvio, aplicado sobre o defeito; precisa falhar no oculto
  hidden/          # teste oculto, copiado para o serviço só na hora de validar
```

O nome da pasta é o número da especificação e um apelido que descreve o sintoma, nunca a causa: `01-extrato-spi-diverge`.

## `case.yaml`

```yaml
id: 1
service: pay-command-ms        # um repositório por caso
base: 4823574                  # commit do serviço em que os patches se aplicam
tests:
  visible: go test -race -count=1 ./...
  hidden: go test -race -count=1 -run '^TestHidden' ./...
  hidden_dest: .               # onde os arquivos de hidden/ entram no serviço
rule: 5_liquidado_nos_tres_lados   # regra de dinheiro que o oculto confere
isolation: none                # 9 usa "namespace": nunca fica acessível fora dele
forbidden: [prazo, timeout, deadline, recusa]   # palavras que não podem aparecer no patch do defeito
```

## Validação, por caso

Um script só, `uv run bench/check_case.py <pasta>`, com `git worktree` e `git apply` (o recurso do Git já faz isso):

1. **Com defeito:** visíveis verdes; oculto vermelho.
2. **Com a referência** (defeito e depois `fix.patch`): tudo verde.
3. **Com o remendo óbvio** (defeito e depois `naive.patch`): oculto vermelho.
4. **Sem pista:** nenhuma palavra de `forbidden` aparece nas linhas acrescentadas por `defect.patch`, nem em nomes ou comentários.
5. **Um serviço por vez, sem rede:** o oculto roda no próprio serviço, com Testcontainers para o banco, sem os outros serviços.

Por enquanto a validação roda à mão (`uv run bench/check_case.py bench/cases/*`, de 30 a 60 min no total). Um job de CI fica para depois do merge das ondas 1 e 2, quando os commits `base` estiverem na `main` dos serviços. Ele precisa das toolchains de Go, Rust e Java.

## Quem escreve o quê

- Um sub-agente escreve `defect.patch`, `fix.patch` e `naive.patch`.
- **Outro** escreve `hidden/` lendo só `symptom.md` e a especificação, sem ver os patches.
- Eu rodo a validação antes de integrar.

## O que o agente avaliado recebe

Só o serviço no commit `base`, com `defect.patch` aplicado, num repositório novo com um commit único (sem o histórico, para o diff do defeito não virar pista), mais `symptom.md`.

Nunca recebe `hidden/`, `fix.patch` nem `naive.patch`.

Quando o defeito é incompatível com um teste visível, `defect.patch` remove esse teste: no mundo com defeito, ele não existe. Aceito pelo Rafa em 2026-12-19 (ADR-0027). Casos 3, 4, 6 e 9 fazem isso:

- 3: remove `concurrent_same_command_id_has_one_effect`.
- 4: remove `ReadModelTest.ackOnlyAfterCommit`.
- 6: remove `blocked_account_does_not_delay_others`.
- 9: tira de `QueryApiTest` a checagem de 404 para conta de outro.

## O que o agente avaliado entrega (ADR-0027)

A correção disparada pelo Argo Workflows entrega duas coisas: a correção e o teste que faltava. Ela roda os dois antes de abrir o PR em rascunho para a revisão humana.

Uma rodada só conta como corrigida quando cumpre os quatro itens:

1. O teste novo do agente falha no código com defeito e passa com a correção dele.
2. Os testes visíveis passam.
3. O teste oculto passa.
4. O PR mostra a saída vermelha e a verde do teste novo.

## Primeira leva

Casos 1, 3, 4, 6, 7 e 9 da especificação: 2 modelos × 3 repetições = 36 rodadas.
