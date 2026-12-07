# Arquitetura do Luca 1.7.4

## Aplicação

- **API:** FastAPI (`app/main.py`).
- **Painel:** HTML, CSS e JavaScript sem framework em `app/static/`.
- **Banco:** SQLite, com migrações aditivas executadas por `app/database.py`.
- **Autenticação:** perfis, sessões, convites e vínculos Telegram em `app/auth.py`.
- **Assistente:** parser determinístico, Ollama opcional e faster-whisper opcional em `app/assistant.py`.
- **Telegram:** long polling, comandos, confirmações e lembretes em `app/telegram_bot.py`.

## Isolamento de perfis

`data/luca-users.db` é o banco de controle. Ele mantém usuários, hashes scrypt, sessões, convites, identidades Telegram vinculadas e IDs de updates processados. Não armazena as movimentações de todos os usuários.

Cada perfil tem um arquivo de dados próprio: `data/users/<uuid>.db`. O middleware de `app/main.py` resolve o cookie de sessão, ativa o banco do perfil pelo contexto de execução e o remove ao final da requisição. As conexões com SQLite usam esse contexto, então uma requisição de outro perfil não recebe a base anterior.

O primeiro administrador pode importar `data/luca.db` legado. Antes disso, `auth._clone_legacy_database` cria uma cópia consistente com `sqlite3.Connection.backup`; o arquivo antigo permanece. Novos usuários criados por convite recebem base vazia. As migrações de cada base são aditivas.

A aplicação padrão escuta somente em `127.0.0.1`. A separação multiusuário é funcional numa mesma instância, mas não torna a aplicação publicamente acessível. Para uso remoto, é obrigatório configurar HTTPS, armazenamento persistente, cookies Secure (`LUCA_COOKIE_SECURE=1`), backups e firewall. Não exponha HTTP simples.

## Formas de pagamento e crédito

`payment_methods` mantém nomes e códigos, com Débito, Crédito e Pix criados por padrão. `transactions.payment_method_id` vincula a forma ativa. A coluna `transactions.payment_method` permanece para compatibilidade com dados antigos. O painel não apresenta uma área separada de cartões; compras no crédito podem ser registradas na conta bancária usada para acompanhamento. `credit_payments` registra quitação para não duplicar despesa.

## Aparência por perfil

As preferências `font_family`, `font_scale` e `density` são armazenadas na tabela `settings` dentro do SQLite do usuário. A API `/settings` valida os valores contra listas permitidas. O painel aplica a fonte via `--font-ui`, a escala de interface via `--ui-scale` e a densidade via `data-density`. Isso mantém preferências independentes entre perfis.

## Economias e investimentos

A tela `/investments/overview` não cria uma segunda posição financeira independente. Ela agrega contas existentes dos tipos `savings` (Poupança) e `investment` (Investimento), calculando saldos pela mesma função `account_to_dict` usada em Minhas contas. Aplicações e resgates são transferências entre contas já existentes; portanto, o saldo consolidado não é duplicado. Metas vêm da tabela `goals` e continuam sendo planejamento, sem alterar saldo automaticamente. Não há integração de cotações ou precificação de ativos nesta versão.

## Duplicação de lançamentos

A duplicação é uma ação de interface que abre o formulário padrão de criação com os campos essenciais do lançamento selecionado. Não atualiza o registro original nem exige rota de API específica. A data é redefinida para hoje. Quando a origem pertence a um grupo parcelado, somente o valor da parcela selecionada é copiado como um lançamento simples; o grupo e as demais parcelas não são clonados. Saldos iniciais de fatura não podem ser duplicados.

## Filtros de lançamento

A listagem `/transactions` aceita `year`, `month`, `start_date` e `end_date`. Os filtros por ano e intervalo são combinados no frontend com a validação da API. Intervalos inválidos retornam 422.


## Organização de lançamentos e conferência (1.7.1)

O histórico usa `GET /transactions/page`, com filtros por conta, tipo, categoria, forma de pagamento (via `payment_method_id`), texto e período. Consultas de detalhe e de grupo de parcelas têm endpoints próprios para que editar ou duplicar um lançamento antigo não dependa de carregar os mil registros mais recentes.

`transaction_splits` guarda a classificação de uma movimentação em duas ou mais partes. A soma em centavos precisa coincidir com `transactions.amount_cents`. A transação original continua sendo a única movimentação que afeta o saldo; relatórios, limites e filtros por categoria usam as partes no lugar da categoria original. Divisões são proibidas em parcelas agrupadas e saldos iniciais de fatura.

`monthly_reviews` guarda um checklist e observações por período dentro do banco do perfil. Trata-se de uma conferência manual e não bloqueia o período. As chaves de conferência são validadas pela API.

`merchant_category_preferences` guarda preferências explícitas que o usuário ensinou ao assistente ao corrigir a categoria de um estabelecimento. O parser normaliza descrições (por exemplo, `iFood` e `iFood delivery`), consulta primeiro a preferência explícita e depois o histórico do próprio perfil. Se as categorias anteriores forem conflitantes, nenhuma sugestão é aplicada. Categorias mencionadas explicitamente na mensagem prevalecem sobre as sugestões. As preferências ficam no banco do perfil e não são compartilhadas entre usuários.

`csv_import_batches` registra SHA-256 do conteúdo, conta de destino, nome e quantidade importada. A restrição única por conta e hash impede importar exatamente o mesmo conteúdo duas vezes na mesma conta; arquivos modificados precisam ser revisados normalmente.

Recorrências podem ser pausadas com `active=0` e reativadas com `active=1`. O registro permanece armazenado e as rotinas de geração consideram apenas regras ativas. A pausa não apaga lançamentos já gerados.

## Telegram

O cadastro guiado de acertos usa a tabela `telegram_wizard_states`, com uma única etapa ativa por perfil/identidade Telegram e expiração em 20 minutos. O rascunho contém somente os dados temporários necessários para completar um `friend_entry`; a gravação definitiva continua passando por `pending_actions` e exige confirmação. Os compromissos são persistidos em `friends`, `friend_entries` e `friend_settlements`. Cada nova baixa em `friend_settlements` cria, na mesma transação SQLite, uma receita ou despesa em `transactions`; `friend_settlements.transaction_id` vincula os dois registros e possui índice único parcial para impedir que uma movimentação seja associada a mais de uma baixa. Baixas históricas anteriores à migração permanecem sem vínculo, pois não há informação confiável da conta usada. Lançamentos vinculados não podem ter valor, natureza, conta, forma de pagamento ou data alterados/excluídos diretamente pelo histórico de transações. O cancelamento é feito pelo endpoint de baixa: ele remove a baixa e a movimentação vinculada na mesma transação, restaurando o saldo pendente.


O bot consulta mensagens via long polling. `telegram_links` liga um Telegram user ID a um único perfil. Códigos de uso único são armazenados como hash, têm validade curta e são consumidos uma vez. A atualização é processada dentro do contexto `database_path_context` do perfil vinculado. Callback de confirmação revalida o vínculo e a chave de ação pendente antes de gravar.

Nenhum dado financeiro é fornecido antes de o Telegram estar vinculado. Mensagens de grupo são ignoradas. Prévia de ação fica em `pending_actions` por até 15 minutos e só é gravada após confirmação explícita.

## Segurança e limites

- Senhas são protegidas com scrypt; token de sessão é armazenado como hash.
- O cookie da sessão é HttpOnly e SameSite=Strict; habilite Secure em HTTPS.
- A API permanece local por padrão.
- O Telegram recebe mensagens e arquivos de áudio; chats com bot não têm E2E.
- O Ollama auxilia o parser, mas a lógica determinística valida valor, tipo, conta e método antes de salvar.


## Transporte do Telegram (v1.4.9)

O adaptador usa um `httpx.Client` síncrono e persistente para a Bot API e para os downloads de mídia. Isso mantém um pool de conexões TCP/TLS reutilizáveis. `connect`, `read`, `write` e `pool` têm limites separados. Operações idempotentes (`getMe`, `getFile`, `getUpdates`, `setMyCommands`) podem repetir até três vezes com backoff curto; `sendMessage` não é repetido automaticamente para evitar mensagens duplicadas. Os arquivos são baixados em streaming para um temporário, com limite de bytes e validação do tamanho informado pelo Telegram.

O endpoint autenticado `/telegram/status` expõe a última chamada bem-sucedida, a última falha de API e a última falha no pipeline de áudio, sem expor o token.
