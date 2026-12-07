# Atualização incremental para o Luca 1.4.0

Esta versão acrescenta perfis, banco separado por usuário, novas formas de pagamento, nomenclaturas de navegação, filtros de período e comandos ampliados do Telegram. **Não instale por cima da pasta anterior e não apague o banco antigo.**

## Antes de começar

1. Abra o Luca antigo e confira se o painel e o Telegram estão funcionando.
2. Pare o Luca com `Ctrl+C`, ou pare a tarefa `Luca Assistente Financeiro` no Agendador de Tarefas do Windows.
3. Faça uma cópia completa da pasta `data/` para outra pasta de backup.
4. Copie o arquivo `.env` para um local seguro. Ele pode conter o token do Telegram e outras configurações secretas.
5. Não compartilhe esses backups nem os envie ao GitHub.

## Instalar a nova versão

1. Extraia o ZIP v1.4.0 em uma pasta nova, por exemplo `C:\Luca-v1.4.0`.
2. Copie o `.env` antigo para a nova pasta. Não substitua o token Telegram por um valor em branco.
3. Copie toda a pasta `data/` da instalação anterior para a nova pasta, preservando os arquivos existentes. Não copie `.venv`, logs ou caches.
4. Execute `iniciar.bat` na nova pasta.

## Primeira abertura com perfis

### Se ainda não havia criado login/perfil

1. O Luca mostrará a tela de configuração inicial.
2. Crie seu perfil administrador usando seu nome, e-mail e senha forte (mínimo de 10 caracteres).
3. Se o banco anterior `data/luca.db` estiver presente, ele será copiado para `data/users/<id-do-perfil>.db`.
4. Antes da cópia, o Luca cria um backup consistente de SQLite chamado `luca-backup-before-user-migration-AAAAmmdd-HHMMSS.db` (o nome pode incluir um sufixo se já existir).
5. O `data/luca.db` original permanece intacto. Não o apague até validar seus saldos e lançamentos.

### Se já havia perfis na instalação

A nova versão utiliza `data/luca-users.db` e `data/users/`. Copie ambos preservando a estrutura completa. Entre com seu e-mail e senha antigos; não crie outro administrador.

## Telegram com perfis

A versão nova deixou de usar `TELEGRAM_ALLOWED_USER_ID` como autorização global. O token continua em `TELEGRAM_BOT_TOKEN`, mas cada perfil agora vincula seu próprio Telegram:

1. Entre no seu perfil.
2. Abra **Configurações → Luca no Telegram → Gerar código de vínculo**.
3. Envie `/vincular CÓDIGO` em conversa privada com o bot.
4. O código expira em 10 minutos e só pode ser usado uma vez.
5. Cada amigo precisa ter seu perfil e gerar seu próprio código.

A configuração antiga `TELEGRAM_ALLOWED_USER_ID` pode permanecer no `.env` por compatibilidade textual, mas não é usada para autorizar perfis e pode ser removida. Não é necessário cadastrar ID manualmente.

## Mudanças no sistema

- A navegação usa **Devendo / A receber** e **Limites mensais**.
- O menu separado de cartões foi removido. Compras são lançadas em uma conta normal com forma de pagamento Crédito. O histórico antigo de cartões continua preservado; não remova contas antigas até validar os dados.
- A tela Configurações permite cadastrar formas de pagamento. Débito, Crédito e Pix são as opções padrão.
- Os filtros de lançamento permitem mês, ano, intervalo digitado (`dd/mm/aaaa`) ou todo o período.
- Cada usuário possui arquivo SQLite separado.
- Migrações são aditivas. A cópia de backup e a cópia da base legada não são uma substituição destrutiva.

## Depois da atualização

1. Confira contas, saldos e 10 a 20 lançamentos recentes.
2. Confira se a forma de pagamento aparece nos registros históricos.
3. Confira limites, metas e Devendo / A receber.
4. Vincule o Telegram e teste `/saldo`, `/contas`, `/credito` e `/devendo`.
5. Reinstale a tarefa automática a partir da nova pasta executando `instalar_inicio_automatico.bat`.
6. Mantenha a instalação e o backup antigos até confirmar que está tudo certo.

## Convidar amigos e acesso remoto

O administrador pode gerar convites em **Configurações → Usuários e convites**. Cada amigo cria um perfil isolado. Porém, a instalação padrão escuta somente em `127.0.0.1`: ela não fica disponível no computador do amigo. Para uso remoto, hospede em servidor com HTTPS, armazenamento persistente, cookies `Secure`, backups e firewall; não publique Uvicorn/HTTP diretamente na internet.

## Recuperação

Se algo não parecer correto:

1. Pare a nova versão.
2. Não execute novamente até guardar a pasta `data/` e logs.
3. Restaure a cópia completa da pasta `data/` e o `.env` ou volte temporariamente à instalação antiga.
4. Não apague `luca.db`, `luca-users.db`, `users/` nem arquivos `*-backup-before-user-migration-*`.
