# Atualização para Luca 1.4.8

Esta versão corrige a incompatibilidade que causava o erro:

`TypeError: open() got an unexpected keyword argument 'metadata_errors'`

O faster-whisper 1.2.1 utiliza esse argumento ao abrir o WAV; o PyAV 19 o removeu. O instalador agora mantém PyAV abaixo da versão 19, que continua compatível com a versão atual do faster-whisper.

## Como atualizar

1. Encerre o Luca.
2. Faça backup da pasta `data` e do arquivo `.env`.
3. Extraia a versão 1.4.8 em uma pasta nova.
4. Copie o `.env` e a pasta `data` da instalação anterior. Não copie a pasta `.venv`.
5. Execute `iniciar.bat` uma vez.
6. Execute `instalar_audio.bat` na pasta nova. O instalador instalará `faster-whisper` e `av>=11,<19` no mesmo ambiente virtual.
7. Reinicie o Luca.
8. Consulte `http://127.0.0.1:8000/assistant/audio/status`. O campo `decoder.faster_whisper_compatible` deve aparecer como `true`.
9. Envie uma mensagem de voz curta no Telegram e confira a transcrição antes de confirmar qualquer lançamento.

## O que foi alterado

- O instalador não atualiza mais PyAV para a versão 19 ou superior.
- O instalador valida a versão instalada e falha com mensagem clara se a combinação continuar incompatível.
- O backend verifica a compatibilidade antes de iniciar o Whisper.
- O endpoint de status expõe um aviso específico para a combinação PyAV/faster-whisper.
- Nenhuma migração de banco de dados; lançamentos, contas, categorias, configurações e dicionário são preservados.

**Importante:** instale novamente o suporte de áudio com `instalar_audio.bat` da versão 1.4.8. Apenas copiar o `.env` e os dados não substitui a atualização das dependências do ambiente virtual.
