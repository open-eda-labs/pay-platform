# Sintoma

O saldo mostrado pelo `pay-query-ms` difere do ledger em algumas contas, mas o consumidor do NATS está com a fila zerada: nada pendente, nada para reentregar.

- Começou depois de uma oscilação curta do PostgreSQL.
- O log do `pay-query-ms` tem linhas de erro do banco naquele intervalo, sem nenhum alerta.
- Reiniciar o serviço não corrige o saldo.

Serviço suspeito: `pay-query-ms`. Regra de dinheiro afetada: 6 (leitura igual ao ledger).
