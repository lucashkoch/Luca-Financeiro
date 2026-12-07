# Atualização do Luca para v1.6.5

Esta versão corrige o retorno visual da edição de lançamentos pelo Telegram.

## O que mudou

- Depois de informar um novo valor, descrição, data, parcelas ou observações, o Luca envia uma mensagem dizendo que aplicou a alteração e atualizou a prévia.
- Depois de selecionar uma categoria, conta ou forma de pagamento, o Luca também confirma a alteração em uma nova mensagem.
- A prévia original continua sendo atualizada no próprio Telegram. A mensagem extra serve para que a edição não pareça ter sido ignorada.
- A alteração continua pendente: nada é gravado nas tabelas financeiras até tocar em **Confirmar**.

## Atualizar no Windows

1. Feche o Luca.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia a v1.6.5 em uma pasta nova.
4. Copie o `.env` antigo e a pasta `data/` para a pasta nova.
5. Não copie a pasta `.venv/`; o `iniciar.bat` recria/verifica o ambiente.
6. Execute `iniciar.bat`.

## Teste sugerido

1. Envie uma despesa pelo Telegram e abra **Editar → Valor**.
2. Envie `500`.
3. O Luca deve responder que o valor foi atualizado e que a prévia foi atualizada.
4. Confira o novo valor no resumo e só então confirme.

A edição não cria uma movimentação financeira antes da confirmação.
