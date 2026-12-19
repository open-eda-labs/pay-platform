# Sintoma

O recon do fim do dia acusa diferença entre o extrato do SPI e o ledger: pagamentos que o SPI liquidou (ACSC) aparecem no `pay-command-ms` como recusados, e o dinheiro voltou para o disponível do cliente no ledger.

- Nenhum serviço caiu e nenhuma resposta foi 5xx.
- Os pagamentos afetados são poucos e não seguem um valor nem uma conta.
- No horário de pico do SPI, a quantidade cresce.

Serviço suspeito: `pay-command-ms`. Regra de dinheiro afetada: 5 (liquidado nos três lados).
