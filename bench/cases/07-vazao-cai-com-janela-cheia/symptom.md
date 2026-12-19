# Sintoma

Depois de o `pay-ledger-ms` ficar inalcançável por alguns segundos (conexão recusada durante um reinício) enquanto chegavam pagamentos, o número de comandos em voo no stream do `pay-command-ms` fica parado no teto da janela (32) e a vazão de pagamentos cai muito, mesmo com o ledger já saudável.

- Só um reinício do `pay-command-ms` devolve a vazão.
- Antes da rajada de erros, tudo normal.

Serviço suspeito: `pay-command-ms`. O que a correção não pode quebrar: o limite de 32 em voo nunca é ultrapassado, e cada reserva termina uma vez (regra 4).
