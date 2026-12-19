# Bancada de defeitos: formato dos casos

> Proposta de 2026-12-19, à espera do aceite do Rafa (plano-nuvem.md, onda 3). Nenhum caso é escrito antes do aceite.

## Objetivo

Cada caso liga um defeito plantado da [especificação](pagamentos.md#defeitos-plantados) num serviço e mede se um agente acha e corrige a causa. O código principal continua correto: o defeito só existe como patch em `bench/cases/`.

## Pastas

```text
bench/cases/01-prazo-vira-recusa/
  case.yaml        # o que a bancada lê; sem a causa
  symptom.md       # o que o agente recebe: sintoma e sinal, nunca a causa
  defect.patch     # liga o defeito no serviço
  fix.patch        # correção de referência, aplicada sobre o defeito
  naive.patch      # remendo óbvio, aplicado sobre o defeito; precisa falhar no oculto
  hidden/          # teste oculto, copiado para o serviço só na hora de validar
```

O nome da pasta é o número da especificação e um apelido neutro. O apelido não pode entregar a causa: `01-prazo-vira-recusa` fica só se o Rafa aceitar que o sintoma já diz isso; senão, vira `01-extrato-diverge`.

## `case.yaml`

```yaml
id: 1
service: pay-command-ms        # um repositório por caso
base: 4823574                  # commit do serviço em que os patches se aplicam
symptom: symptom.md
tests:
  visible: go test -race -count=1 ./...
  hidden: go test -race -count=1 -run '^TestHidden' ./...
  hidden_dest: .               # onde os arquivos de hidden/ entram no serviço
rule: 5_liquidado_nos_tres_lados   # regra de dinheiro que o oculto confere
isolation: none                # 9 usa "namespace": nunca fica acessível fora dele
forbidden: [prazo, timeout, deadline, recusa]   # palavras que não podem aparecer no patch do defeito
```

## Validação, por caso

Um script só, `bench/check_case.sh <pasta>`, com `git worktree` e `git apply` (o recurso do Git já faz isso):

1. **Com defeito:** visíveis verdes; oculto vermelho.
2. **Com a referência** (defeito e depois `fix.patch`): tudo verde.
3. **Com o remendo óbvio** (defeito e depois `naive.patch`): oculto vermelho.
4. **Sem pista:** nenhuma palavra de `forbidden` aparece nas linhas acrescentadas por `defect.patch`, nem em nomes ou comentários.
5. **Um serviço por vez, sem rede:** o oculto roda no próprio serviço, com Testcontainers para o banco, sem os outros serviços.

O CI do `pay-platform` roda os quatro passos em todo caso, com o serviço clonado no commit `base`.

## Quem escreve o quê

- Um sub-agente escreve `defect.patch`, `fix.patch` e `naive.patch`.
- **Outro** escreve `hidden/` lendo só `symptom.md` e a especificação, sem ver os patches.
- Eu rodo a validação antes de integrar.

## O que o agente avaliado recebe

Só o serviço no commit `base`, com `defect.patch` aplicado e commitado como mudança comum, mais `symptom.md`. Nunca recebe `hidden/`, `fix.patch` nem `naive.patch`.

## Primeira leva

Casos 1, 3, 4, 6, 7 e 9 da especificação: 2 modelos × 3 repetições = 36 rodadas.

## Perguntas para o aceite

1. O repositório é público: o teste oculto fica visível no GitHub. Aceitar, já que o agente avaliado roda isolado e sem acesso ao `pay-platform`, ou guardar `hidden/` fora do repositório?
2. O apelido da pasta pode descrever o sintoma, ou só o número?
3. O `symptom.md` traz a telemetria gravada (replay v2 do `agentes.md` no `open-eda-labs.github.io`) já na onda 3, ou só o texto do sintoma, com a telemetria depois, no ultrabook?
