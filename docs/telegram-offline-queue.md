# Mensagens do Telegram recebidas enquanto o Luca está offline

O Luca usa long polling (`getUpdates`). O Telegram mantém atualizações pendentes por até 24 horas. Quando o computador volta a funcionar, o Luca busca as atualizações ainda disponíveis e as grava no banco central de controle antes de avançar o `offset`.

## Como a fila funciona

1. O poller chama `getUpdates` com o último `next_offset` persistido.
2. A resposta completa é salva em `telegram_inbox`. A gravação das mensagens e a atualização do próximo offset acontecem na mesma transação SQLite.
3. Só depois dessa transação o próximo `getUpdates` usa o offset seguinte, confirmando ao Telegram que as atualizações anteriores já foram recebidas.
4. Dois workers independentes processam a fila: um para texto, comandos e callbacks (`general`), outro para mensagens de voz/áudio (`audio`). Cada worker mantém a ordem dos itens prontos do seu tipo.
5. Um item aguardando retentativa não bloqueia os próximos itens prontos. Por isso, um `getFile` lento não impede o Luca de responder a novas mensagens de texto. Em situações de falha e retentativa, a ordem final entre áudio e texto pode diferir da ordem original de envio.
6. Cada item fica como `queued`, `processing`, `processed`, `failed` ou `ignored`. Uma concessão (`lease`) interrompida por queda do processo é recuperada no próximo início.

A chave `(bot_id, update_id)` impede inserir o mesmo update mais de uma vez. A migração também consulta a tabela de deduplicação usada por versões anteriores para não repetir mensagens já tratadas antes da fila persistente.

## O que acontece com cada mensagem

- Texto claro e completo, com intenção explícita, conta e categoria reconhecidas e pagamento identificado quando se tratar de despesa: no modo `mixed`, o Luca registra automaticamente e envia uma confirmação informativa.
- Texto ambíguo ou incompleto: o Luca não registra. Ele pede informações ou cria uma prévia para confirmação.
- Áudio: sempre passa por transcrição e prévia de confirmação. O modo automático não é aplicado a transcrições, pois uma palavra reconhecida incorretamente poderia alterar o lançamento.
- Comandos e operações de cadastro: mantêm o fluxo de confirmação original.
- Confirmações de lançamento: o lançamento e a remoção da ação pendente ficam na mesma transação SQLite do perfil, evitando duplicação quando o update de callback é recebido novamente.

Pré-visualizações produzidas por mensagens recuperadas ficam válidas por 7 dias. As prévias de mensagens normais continuam expirando em 15 minutos.

## Comandos

- `/fila`: mostra mensagens aguardando, em processamento ou com falha para o Telegram vinculado.
- `/reprocessar`: tenta novamente mensagens que terminaram em falha para aquele usuário. Não reprocessa mensagens de outras contas vinculadas.

Falhas transitórias de rede em etapas idempotentes, como `getFile` e download, são reenfileiradas com intervalo progressivo. `getFile` usa uma espera mais curta por tentativa; o download tem uma retentativa imediata para falhas/truncamentos e depois volta à fila se continuar falhando. Falhas permanentes ficam em `failed` e precisam de `/reprocessar` depois que a causa for corrigida.

## Configurações

```dotenv
# Tempo sem polling a partir do qual uma mensagem é considerada recuperada.
TELEGRAM_OFFLINE_THRESHOLD_SECONDS=120

# mixed: texto recuperado claro pode ser registrado automaticamente.
# confirm: todo texto recuperado exige confirmação.
TELEGRAM_RECOVERED_TEXT_MODE=mixed
```

Use `confirm` se preferir que todas as mensagens recuperadas aguardem aprovação. Áudios sempre exigem confirmação nos dois modos.

Na primeira inicialização da fila, quando ainda não existe um horário de polling bem-sucedido salvo, qualquer atualização pendente é tratada com confirmação. Isso evita interpretar mensagens antigas como se fossem comprovadamente enviadas durante uma interrupção conhecida.

## Limite de 24 horas

A fila SQLite protege atualizações depois que o Luca as buscou e persistiu localmente. Se o computador ficar desligado enquanto o Luca não consegue buscar as mensagens por mais de 24 horas, o Telegram pode descartar essas atualizações antes de elas chegarem ao banco local. Para eliminar essa dependência do PC, a solução é hospedar o Luca continuamente em um servidor com HTTPS e armazenamento persistente, usando webhook ou long polling.

## Armazenamento

A fila é compartilhada pelos perfis em `data/luca-users.db`. O corpo das atualizações processadas/ignoradas é mantido por até 30 dias e depois removido para limitar o armazenamento de textos e IDs de arquivos. Itens em falha são mantidos até serem reprocessados ou tratados.
