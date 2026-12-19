# Sintoma

O p99 do `LedgerService.Execute` sobe para todas as contas ao mesmo tempo quando uma única conta recebe muitos comandos seguidos. A vazão total cai, embora CPU e banco tenham folga.

- Contas sem nenhuma relação com a conta movimentada também ficam lentas.
- O saldo continua correto.

Serviço suspeito: `pay-ledger-ms`. Regra de dinheiro que a correção não pode quebrar: 2 (disponível nunca negativo).
