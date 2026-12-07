# Atualizar para o Luca 1.3.0

A versão 1.3.0 adiciona integração opcional com Telegram por long polling, processamento local de mensagens de voz, lembretes enviados pelo bot e inicialização automática pelo Agendador de Tarefas do Windows.

## Preservar seus dados

1. Encerre o Luca.
2. Faça uma cópia de segurança de `data/luca.db` (ou `data/pierre.db`, caso sua instalação ainda use o banco legado) e do `.env`.
3. Extraia a versão 1.3.0 em uma nova pasta.
4. Copie o banco de dados para a pasta `data` da nova instalação, mantendo o nome original.
5. Se já usa `.env`, copie os valores pessoais para o novo `.env` criado a partir de `.env.example`. Inclua também as novas linhas `TELEGRAM_BOT_TOKEN` e `TELEGRAM_ALLOWED_USER_ID` caso vá ativar o bot. Não substitua o banco antigo por um banco vazio.
6. Execute `iniciar.bat` e confira contas, saldos e lançamentos.

Não há migração de tabelas financeiras nesta versão. A nova integração usa as tabelas de ações pendentes e de atualizações processadas já criadas nas versões anteriores.

## Ativar Telegram

Siga [`telegram-setup.md`](telegram-setup.md). O token e o ID autorizado são opcionais; sem token, o painel local continua funcionando normalmente.

## Ativar inicialização automática

Depois de confirmar que o Luca inicia corretamente, execute `instalar_inicio_automatico.bat`. Isso registra uma tarefa do Windows para iniciar o serviço em segundo plano no logon do usuário atual. Para remover, execute `remover_inicio_automatico.bat`.

A aplicação continua vinculada a `127.0.0.1`; nenhum acesso público é aberto.
