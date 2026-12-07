# Configurar o Luca no Telegram (v1.4.0)

A integração usa a Telegram Bot API oficial com long polling. O Luca inicia conexões HTTPS de saída e consulta as mensagens; não precisa de webhook nem endereço público.

## 1. Criar um único bot

1. Abra [@BotFather](https://t.me/BotFather).
2. Envie `/newbot` e siga as instruções.
3. Copie o token e guarde-o como segredo.

## 2. Configurar o token

No `.env` da instalação, informe:

```dotenv
TELEGRAM_BOT_TOKEN=COLE_AQUI_O_TOKEN_DO_BOTFATHER
TELEGRAM_POLL_TIMEOUT=25
TELEGRAM_REMINDER_CHECK_SECONDS=60
TELEGRAM_MAX_AUDIO_MB=20
```

Reinicie o Luca. Não coloque o token em capturas de tela, mensagens, logs públicos ou GitHub. Se o token for exposto, revogue-o no BotFather e atualize o `.env`.

## 3. Vincular cada perfil ao bot

1. Entre no painel Luca com seu perfil.
2. Abra **Configurações → Luca no Telegram**.
3. Clique **Gerar código de vínculo**.
4. Abra o bot em conversa privada e envie exatamente `/vincular CÓDIGO`.
5. O bot confirma o nome do perfil ao qual a conversa foi vinculada.

O código tem validade de 10 minutos e só pode ser usado uma vez. Cada pessoa gera seu próprio código no próprio perfil. O mesmo bot pode atender diversos perfis: o Telegram ID seleciona o banco SQLite individual daquele usuário.

A autorização antiga por `TELEGRAM_ALLOWED_USER_ID` foi removida. Não é necessário preencher esse campo no `.env` nem descobrir ID numérico manualmente.

## 4. Convidar amigos

O administrador gera convites pelo painel em **Configurações → Usuários e convites**. O amigo cria um perfil com e-mail e senha por meio do código de convite, depois gera seu próprio código de vínculo do Telegram.

A instalação padrão é local (`127.0.0.1`). Para o amigo acessar o painel a partir de outro computador, a aplicação precisa estar hospedada com HTTPS e armazenamento persistente. Ele poderá usar Telegram com o bot enquanto o serviço que executa o polling estiver ligado.

## 5. Comandos

| Comando | Ação |
|---|---|
| `/start` | Iniciar |
| `/ajuda` | Exemplos de linguagem |
| `/saldo` | Saldo total |
| `/contas` | Saldos das contas |
| `/credito` | Crédito pendente |
| `/lancamentos` | Últimos registros e IDs |
| `/limites` | Limites mensais |
| `/metas` | Metas de economia |
| `/devendo` | A pagar / a receber |
| `/formas` | Formas de pagamento |
| `/recorrencias` | Recorrências |
| `/lembretes` | Lembretes ativos/vencidos |
| `/confirmar` | Confirmar ação pendente |
| `/cancelar` | Cancelar ação pendente |
| `/vincular CÓDIGO` | Vincular o perfil |

Para cadastrar contas, formas, limites, metas, compromissos entre amigos e recorrências, fale naturalmente conforme [`catalogo-de-frases.md`](catalogo-de-frases.md). As alterações são sempre apresentadas para confirmação.

## 6. Áudio

Execute `instalar_audio.bat` no Windows. O primeiro áudio baixa o modelo faster-whisper selecionado. O arquivo é baixado temporariamente do Telegram, transcrito no computador e removido após o processamento. Há um limite de tamanho configurável, com máximo de 20 MB. A versão 1.4.9 usa conexões HTTP reutilizáveis e retenta falhas transitórias em `getFile` e no download. Para investigar falhas intermitentes, entre no painel e consulte `/telegram/status`: ele informa o último método da Bot API, duração, quantidade de tentativas e etapa da última falha de áudio.

## 7. Privacidade

- O texto e o áudio passam pela infraestrutura do Telegram.
- Conversas com bots não são chats secretos com criptografia ponta a ponta.
- O bot ignora grupos e supergrupos; só processa conversas privadas vinculadas.
- O banco financeiro de cada perfil permanece separado em `data/users/`.
- Não envie senha bancária, token de cartão, código de autenticação ou outros segredos.


## Token exposto ou publicado

Se o token aparecer em um print, log compartilhado, mensagem ou repositório, considere-o comprometido. No `@BotFather`, use `/revoke`, selecione o bot e gere um novo token. Atualize `TELEGRAM_BOT_TOKEN` no `.env` e reinicie o Luca. Não publique o novo token nem envie capturas de tela que mostrem a URL completa da Bot API.

## Foto de perfil do bot

O projeto inclui a marca Luca em `branding/luca-telegram-avatar.jpg`. Por padrão, na primeira conexão com a Bot API, o aplicativo envia essa imagem usando o método `setMyProfilePhoto`. O Luca grava um marcador local com o identificador do bot e o hash da imagem; assim, não repete o upload em toda inicialização e sincroniza novamente quando a imagem muda.

A sincronização não impede o bot de iniciar: se o envio falhar, o erro é registrado no log e o restante do serviço continua. Para desativar, configure `TELEGRAM_PROFILE_PHOTO_ENABLED=0` no `.env`. Para usar outra imagem, substitua o arquivo JPG em `branding/` ou defina `TELEGRAM_PROFILE_PHOTO_PATH` com um caminho relativo à pasta do projeto ou um caminho absoluto. A imagem estática deve estar em JPG, conforme a Bot API.
