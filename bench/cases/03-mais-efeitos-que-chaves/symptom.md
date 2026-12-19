# Sintoma

Depois de um reinício do `pay-ledger-ms` no meio da carga, a contagem de efeitos gravados ficou maior que a de chaves de comando distintas: algumas reservas aparecem duas vezes para o mesmo comando, e o disponível dessas contas ficou menor do que devia.

- Sem reinício, os números batem.
- Nenhum erro no log no momento do reinício.

Serviço suspeito: `pay-ledger-ms`. Regra de dinheiro afetada: 4 (reserva termina uma vez).
