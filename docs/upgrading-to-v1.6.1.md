# Atualização para a versão 1.6.1

Esta versão prepara o suporte de áudio automaticamente ao iniciar o serviço. Não é mais necessário executar `instalar_audio.bat` toda vez que você atualizar o Luca.

1. Pare o Luca.
2. Faça backup de toda a pasta `data/` e do arquivo `.env`.
3. Extraia a versão 1.6.1 em uma pasta nova.
4. Copie o `.env` antigo e toda a pasta `data/` para a nova instalação.
5. Não copie `.venv`; ela será criada novamente.
6. Execute `iniciar.bat`. O serviço verifica faster-whisper, CTranslate2 e PyAV e instala/corrige as dependências de áudio quando necessário.
7. Confira `http://127.0.0.1:8000/assistant/audio/status`. O campo `automatic_setup` deve ser `true`; `model_cached` informa se o modelo selecionado já está baixado.

O modelo Whisper não é baixado durante a inicialização. Se ainda não estiver em cache, será baixado automaticamente quando chegar o primeiro áudio. Esse download inicial exige conexão com a internet e pode demorar.

Se a instalação automática falhar, o Luca ainda inicia para uso do painel e mensagens de texto. Consulte `logs/luca-service.log`. Para executar a verificação/reparação manual, use `instalar_audio.bat` na mesma pasta da instalação.

A atualização não remove dados financeiros e não exige migração dos bancos de perfil. Mantenha a instalação anterior até confirmar que o painel, Telegram e transcrição estão funcionando.
