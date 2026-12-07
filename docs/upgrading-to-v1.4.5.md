# Atualização para o Luca 1.4.5

Esta versão corrige o caminho de decodificação das mensagens de voz e não altera o banco de dados.

## Atualizar sem perder dados

1. Encerre o Luca.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia `luca-assistente-financeiro-v1.4.5.zip` em uma pasta nova.
4. Copie o `.env` antigo para a pasta nova.
5. Copie a pasta `data/` antiga para a pasta nova.
6. Execute `iniciar.bat` e aguarde o painel abrir.
7. Encerre o Luca e execute `instalar_audio.bat` na pasta nova. O instalador valida faster-whisper, CTranslate2, PyAV e as bibliotecas FFmpeg incluídas no PyAV.
8. Reinicie o Luca com `iniciar.bat`.

## Validar o áudio

1. No computador do Luca, abra `http://127.0.0.1:8000/assistant/audio/status`.
2. Confira se `import_ready` é `true` e se `decoder.ready` também é `true`.
3. Envie ao bot uma mensagem de voz curta em conversa privada.
4. O Luca deverá mostrar primeiro a transcrição e, depois, a prévia financeira para confirmação.

Se falhar, copie o JSON completo de `/assistant/audio/status` e a mensagem detalhada que o bot retornar. O log técnico fica em `logs/luca-service.log`. O Luca não cria lançamento quando a transcrição falha.

## O que mudou

- Decodifica .oga/.ogg/Opus com PyAV e normaliza para WAV PCM mono/16 kHz antes do Whisper.
- Desativa VAD no fluxo de mensagens curtas.
- Expõe diagnóstico do decodificador e causa original de falhas.
- Nenhuma migração de banco é necessária.
