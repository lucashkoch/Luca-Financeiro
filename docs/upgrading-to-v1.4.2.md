# Atualização para o Luca 1.4.2

Esta versão melhora o parser de linguagem natural e o diagnóstico/transcrição de áudio. Não exige migração de banco. **Não extraia o ZIP por cima da pasta antiga.**

## 1. Faça backup e pare a versão antiga

1. No terminal do Luca, pressione `Ctrl+C` para encerrar o processo, se estiver aberto.
2. Se a inicialização automática estiver ativa, execute `remover_inicio_automatico.bat` na pasta antiga. Isso remove a tarefa do próximo logon. Caso a instância antiga continue em execução, abra o Agendador de Tarefas do Windows, localize **Luca Assistente Financeiro** e escolha **Finalizar**.
3. Copie a pasta `data/` e o arquivo `.env` para um local de backup seguro. O `.env` contém o token do Telegram e configurações privadas; não o envie a ninguém.

## 2. Extraia em uma pasta nova

1. Extraia `luca-assistente-financeiro-v1.4.2.zip` para uma pasta nova, por exemplo `C:\Luca-v1.4.2`.
2. Copie o `.env` da instalação anterior para a nova pasta. **Não substitua esse arquivo pelo `.env.example`**, pois isso apagaria as configurações já existentes.
3. Copie toda a pasta `data/` antiga para a pasta nova, preservando `luca-users.db`, `users/`, bancos por perfil e backups quando existirem.
4. Não copie `.venv/`, `__pycache__/` ou logs antigos. O ambiente virtual será criado na nova pasta.

## 3. Inicie e instale o suporte de áudio

1. Execute `iniciar.bat` na nova pasta. O script usa explicitamente `.venv\Scripts\python.exe` para instalar dependências e executar o serviço.
2. Abra `.env`. Para priorizar a precisão do português brasileiro, configure `WHISPER_MODEL=medium`. Se mantiver o valor anterior `small`, ele continuará sendo utilizado, pois o Luca preserva o `.env` existente. `medium` tende a consumir mais CPU e pode demorar mais para transcrever.
3. Com o Luca parado, execute `instalar_audio.bat` na mesma pasta da nova instalação. O script valida o import pelo mesmo Python usado pelo aplicativo.
4. Feche e inicie novamente o Luca por `iniciar.bat`. O primeiro áudio pode baixar os arquivos do modelo Whisper; mantenha a conexão com a internet até esse primeiro carregamento terminar.

## 4. Verifique a instalação do áudio

Com sessão iniciada no painel, abra `http://127.0.0.1:8000/assistant/audio/status`. Confira:

- `installed`: o pacote está presente neste Python.
- `import_ready`: o pacote e suas dependências internas/DLLs podem ser carregados.
- `python_executable`: caminho exato do Python que atende o painel.
- `model`: modelo configurado no `.env`.

Se `installed` for verdadeiro e `import_ready` falso, consulte `import_error` e `logs/luca-service.log`; não reinstale o pacote aleatoriamente em outro Python.

## 5. Valide os dados antes de remover o backup

Confira o login, os saldos, as contas, os últimos lançamentos, o bot do Telegram e um áudio curto. Faça lançamentos de teste e confira a prévia: o Luca sempre exige confirmação para salvar. Mantenha a instalação e o backup antigos até concluir essas verificações.

## O que mudou

- Mais variações de ordem de frase, verbos e expressões de data.
- Valores falados, inclusive milhares e centavos.
- Melhor limpeza de descrição e categorias para atividades esportivas.
- Correção de colisão entre uma conta chamada `Inter` e a palavra `internet`.
- Transcrição por padrão com `medium`, cache do modelo e mensagens de erro mais precisas.
- Diagnóstico da biblioteca, dependências internas e caminho do Python ativo.
