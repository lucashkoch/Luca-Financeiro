# Atualização para Luca 1.4.9 — Telegram resiliente

Esta versão trata falhas intermitentes ao obter mensagens de voz do Telegram, especialmente timeouts em `getFile`. A implementação anterior abria uma conexão HTTP nova para cada operação e usava um único timeout uniforme.

## O que mudou

- Cliente `httpx.Client` persistente, com pool de conexões e keep-alive compartilhado entre chamadas da Bot API e download de arquivos.
- Timeouts separados para conectar, ler resposta, escrever e aguardar uma conexão do pool.
- Até três tentativas com backoff curto para operações idempotentes (`getFile`, `getUpdates`, `getMe` e `setMyCommands`) e download GET.
- `sendMessage` não recebe retry automático, para não duplicar respostas caso a rede caia depois que o Telegram já recebeu a mensagem.
- Download em streaming, respeitando `TELEGRAM_MAX_AUDIO_MB` e verificando o tamanho anunciado pelo Telegram. Arquivos incompletos são descartados e baixados novamente; só então seguem para o Whisper.
- `/telegram/status` mostra última chamada bem-sucedida, última falha de API e última falha de áudio, incluindo método, tempo e tentativas, sem mostrar o token.

## Como atualizar

1. Encerre o Luca.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia a versão 1.4.9 em uma pasta nova.
4. Copie o `.env` e a pasta `data/` da versão anterior. **Não copie `.venv`**.
5. Execute `iniciar.bat` para instalar/verificar as dependências do projeto. O `httpx` já faz parte de `requirements.txt`; não é necessário instalar uma biblioteca adicional.
6. Reinicie o Luca e envie uma mensagem de voz curta pelo Telegram.

Nenhuma migração de banco é necessária. Contas, lançamentos, categorias, preferências, usuários vinculados e dicionário de linguagem são preservados.

## Como validar

1. No computador do Luca, abra o painel e consulte `http://127.0.0.1:8000/telegram/status` depois de enviar um áudio.
2. Em `last_api_success`, confira o método e a duração da última chamada bem-sucedida.
3. Se falhar, veja `last_api_failure` e `last_audio_failure`; eles indicam se o problema ocorreu em `getFile`, no download ou em outra etapa.
4. Faça duas gravações separadas. A primeira não deve impedir o processamento da segunda.

## Limites e honestidade do teste

A Bot API oficial informa limite de download de 20 MB e orienta chamar `getFile` para obter o caminho, depois baixar o arquivo pelo endpoint de arquivos. O caminho retornado é válido por pelo menos uma hora. O Luca mantém o limite oficial, usa o `file_size` quando disponível e não tenta contornar limites da plataforma.

A suíte automatizada simula respostas HTTP, timeouts, erros 5xx, retry e arquivos truncados. Ela não consegue provar a qualidade da rota entre a rede do seu Windows e os servidores Telegram. Se o endpoint `/telegram/status` continuar registrando timeouts após esta atualização, a próxima etapa é comparar conectividade/DNS/IPv4/IPv6 do seu computador com `api.telegram.org`, pois pode existir instabilidade fora do código do Luca.
