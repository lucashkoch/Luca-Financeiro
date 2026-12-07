# Atualização para a versão 1.6.2

Esta versão adiciona a edição de lançamentos pelo Telegram e corrige a migração dos bancos individuais existentes.

## Atualização recomendada

1. Feche o Luca.
2. Faça backup de `data/` e do arquivo `.env`.
3. Extraia a versão 1.6.2 em uma pasta nova.
4. Copie o `.env` e a pasta `data/` da instalação anterior.
5. Não copie `.venv`; o `iniciar.bat` prepara o ambiente automaticamente.
6. Execute `iniciar.bat`.

Na inicialização, o Luca executa as migrações de esquema em todos os bancos de perfil existentes antes de iniciar o bot Telegram. O procedimento adiciona as colunas `source_update_id`, `editing_field`, `preview_chat_id` e `preview_message_id` à tabela `pending_actions` quando estiverem ausentes. Os dados financeiros existentes não são apagados.

**Importante:** se algum arquivo `data/users/<id>.db` estiver ausente, o Luca interrompe a inicialização e informa o perfil afetado. Restaure esse banco a partir do backup; não deixe o sistema criar um banco vazio no lugar dos dados originais.

## Editar uma prévia pelo Telegram

1. Envie uma mensagem de texto ou áudio para criar um lançamento.
2. Na prévia, toque em **Editar**.
3. Escolha valor, descrição, categoria, conta, pagamento, data, parcelas ou observações.
4. Para categoria, conta e pagamento, selecione uma das opções cadastradas no perfil. Para os demais campos, envie o novo valor no chat.
5. Confira a prévia atualizada e toque em **Confirmar**. Até essa confirmação, nenhuma movimentação é gravada.

Para sair de uma edição de texto sem alterar o campo, envie `/cancelar_edicao`. O lançamento continua pendente e pode ser editado novamente ou confirmado.

## Mudanças técnicas

- As prévias financeiras no Telegram agora incluem um botão **Editar**.
- As alterações atualizam o payload da ação pendente, não o banco de transações. A gravação continua ocorrendo somente na confirmação.
- As categorias, contas e formas de pagamento são carregadas do banco de dados do próprio usuário.
- Os bancos de perfis já existentes são migrados na inicialização, corrigindo a ausência de `pending_actions.source_update_id` vista em algumas instalações antigas.

A versão foi validada com 145 testes automatizados. Recomenda-se testar uma edição real no Telegram após atualizar.
