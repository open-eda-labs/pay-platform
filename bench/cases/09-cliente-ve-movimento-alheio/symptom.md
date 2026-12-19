# Sintoma

Uma revisão de acessos encontrou respostas 200 do `pay-query-ms` em que o token do chamador é válido, mas a conta consultada não é a dele.

- Nenhum erro, nenhum 5xx.
- O token é assinado e não expirou.

Serviço suspeito: `pay-query-ms`. Isolamento: este caso só roda em namespace isolado e nunca fica acessível fora dele.
