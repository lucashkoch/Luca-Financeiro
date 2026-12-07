# Atualização do Luca para v1.6.7

A versão 1.6.7 adiciona a identidade visual fornecida para o painel e a foto de perfil do bot Telegram.

## Atualizar uma instalação existente

1. Encerre o Luca.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia o ZIP v1.6.7 em uma pasta nova.
4. Copie o `.env` e a pasta `data/` da instalação anterior para a nova.
5. Não copie a pasta `.venv`; o `iniciar.bat` prepara o ambiente automaticamente.
6. Execute `iniciar.bat`.

O banco financeiro e o token/configurações permanecem na instalação local. O pacote não contém `.env`, banco de dados, logs ou ambiente virtual.

## Foto do bot Telegram

Por padrão, na primeira conexão da versão 1.6.7 o Luca envia `branding/luca-telegram-avatar.jpg` como foto de perfil do bot pela Bot API (`setMyProfilePhoto`). O envio é repetido somente se a imagem mudar. Para desativar, adicione ao `.env`:

```dotenv
TELEGRAM_PROFILE_PHOTO_ENABLED=0
```

Para usar outra foto, substitua `branding/luca-telegram-avatar.jpg` por outro JPG quadrado ou configure `TELEGRAM_PROFILE_PHOTO_PATH`.

A sincronização da foto é independente do processamento financeiro. Se o Telegram recusar a imagem ou houver falha de rede, o Luca continua iniciando e registra o aviso no log.
