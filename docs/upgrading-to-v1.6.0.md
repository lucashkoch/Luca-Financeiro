# Atualização para a versão 1.6.0

A atualização cria tabelas para o estado do polling e a caixa de entrada persistente do Telegram no banco central de controle. Não apaga lançamentos nem altera os bancos individuais dos usuários, além de criar a tabela de idempotência usada pela recuperação automática de texto.

1. Pare o Luca.
2. Faça backup de toda a pasta `data/` e do arquivo `.env`.
3. Extraia a versão 1.6.0 em uma pasta nova.
4. Copie o `.env` antigo e toda a pasta `data/` para a nova instalação.
5. Não copie `.venv`; ela será criada novamente pelo `iniciar.bat`.
6. No `.env`, confira `TELEGRAM_OFFLINE_THRESHOLD_SECONDS=120` e `TELEGRAM_RECOVERED_TEXT_MODE=mixed`. Para exigir confirmação em todos os textos recuperados, use `confirm`.
7. Inicie o Luca e confira `/telegram/status` no navegador. O objeto `inbox` deve mostrar as contagens da fila.
8. Envie uma mensagem de teste no Telegram e confira se ela aparece na fila e é processada.

O comando `/fila` mostra mensagens aguardando ou com falha. `/reprocessar` tenta novamente as mensagens com falha do usuário vinculado.

**Importante:** o Telegram mantém atualizações pendentes por até 24 horas. Mensagens que não foram buscadas pelo Luca antes desse limite podem não ser recuperáveis. Veja [`telegram-offline-queue.md`](telegram-offline-queue.md).
