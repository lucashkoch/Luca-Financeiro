## 1.9.0 — revisão completa: correções, formatação e produtividade

### Correções
- **Erros internos com números absurdos:** 29 rotas da API respondiam "erro inesperado" com IDs ou valores fora do limite (ex.: `1e309`, IDs com 23 dígitos). Agora respondem 404 ou uma mensagem clara. Valores aceitos: de R$ 0,01 a R$ 999.999.999,99, arredondados para centavos.
- **Mensagens de validação:** apareciam como "[object Object]" ou em inglês ("String should have at least 2 characters"). Agora são frases em português, como "Nome: precisa ter pelo menos 2 caracteres."
- **Saldo previsto no fim do mês** ignorava fatura vencida e não paga, mostrando um saldo melhor do que o real. Agora ela entra nas saídas previstas e aparece na agenda.
- **"Ver fatura" divergia do card da conta:** a fatura de dezembro podia aparecer como R$ 953,46 vencida enquanto o card mostrava R$ 277,81 em aberto. Agora a fatura usa a mesma regra (pagamentos e créditos quitam primeiro a fatura mais antiga) e mostra "Pago ou abatido" e "Falta pagar".
- **Gráfico de categorias** desenhava só as 7 maiores e deixava um buraco na rosca; as demais agora entram como "Outras".
- **Lançamentos em notebook (1366 px):** a busca sumia e os filtros apareciam cortados ("Todos os tip"). No celular, os filtros viravam quadradinhos sem texto.
- **Tabelas no celular** (Lançamentos, Recorrências, Devendo) cortavam o valor e os botões. Agora cada linha vira um cartão.
- **Painel "Transferências e pagamentos de fatura":** o título encostava na borda.

### Formatação
- **Mês em português:** os seletores de mês mostravam o idioma do navegador ("December 2026"). Agora são "dezembro de 2026", com setas e um quadro para escolher o mês.
- **Valores em reais:** os campos aceitam "1.234,56", "12,50" ou "R$ 12" (antes, navegadores em inglês recusavam a vírgula) e formatam ao sair do campo. A API também aceita esse formato.
- **Arquivo:** "Choose File / No file chosen" virou "Escolher arquivo / Nenhum arquivo escolhido".
- **Plurais:** fim de "parcela(s)", "lançamento(s)", "previsão(ões)" e afins no painel, no Telegram e nas mensagens: agora "1 parcela", "3 parcelas".
- **Relatórios:** meses como "jul, ago, set" (antes "07, 08, 09"), escala no gráfico e porcentagem de cada categoria, com a cor do gráfico.
- "Pix" com a grafia oficial em todo lugar; "Fatura vence amanhã" em vez de "em 1 dia(s)".

### Novidades
- **Ações em massa em Lançamentos:** marque vários e mude a categoria, mude a data ou exclua de uma vez.
- **Totais do filtro:** entradas, saídas e resultado de todos os lançamentos do filtro (não só da página).
- **Aviso de duplicado:** ao cadastrar um lançamento com o mesmo valor, na mesma conta e em data próxima de outro, o Luca pergunta antes de gravar.
- **Limite do cartão em contas como a Nubank:** informe o limite em Editar conta → Cartão. O card mostra quanto está disponível (parcelas futuras incluídas, como no banco), e a Visão geral avisa a partir de 80%.
- **"Ver fatura" mais claro:** status (Aberta, Fechada, Vencida, Paga), "Já no banco" × "Ainda não cobrado" (recorrências previstas e compras com data futura) e os pagamentos da fatura na lista.
- **Minhas contas:** suas contas aparecem primeiro; os totais separam "Em contas e carteiras" de "Reservas e investimentos".
- **Atalhos:** `N` abre um novo lançamento; `/` vai para a busca de lançamentos.
- **287 testes aprovados.**

## 1.8.7 — importar do CSV o que falta e cancelar parcelas

- **Importar do CSV:** no resultado de "Comparar CSV", selecione as linhas "Só no Nubank" (ou "Selecionar todas que faltam no Luca") e clique em **Cadastrar selecionadas no Luca**. As compras viram lançamentos no crédito da conta:
  - descrição limpa a partir do nome do banco ("Ifd*45.684.132 Sandra" → "iFood Sandra", "Pg *Evingo" → "Evingo");
  - categoria pelo seu histórico e, sem histórico, pelo dicionário; estornos e créditos vão para Reembolsos (receita no crédito), IOF para Tarifas e encargos;
  - "Parcela 1/N" cria o parcelamento inteiro; uma parcela intermediária entra sozinha, como "(2/N)";
  - importar de novo a mesma linha não duplica.
- **Compra parcelada cancelada:** o botão de excluir de uma parcela agora abre uma janela com **Cancelar parcelas a partir de [data]**, que mantém as parcelas já cobradas, ou **Excluir a compra inteira**. Antes só dava para apagar todas.
- **Corrigido:** o botão "Cadastrar" de uma linha do CSV abria o formulário com o valor multiplicado por 100 (R$ 83,35 virava R$ 8.335,00).
- Dicionário de categorias: "Max" (supermercado) deixa de cair em Assinaturas; 99food, Rappi, Shopee, Amazon, Shein e afins têm categoria.
- **279 testes aprovados.**

## 1.8.6 — forma de pagamento padrão por conta

- Em **Minhas contas → Editar → Preferências**, cada conta pode ter a sua **forma de pagamento padrão** (ex.: Nubank → Crédito, Caixa → Pix). "Usar o padrão geral" mantém a forma definida em Configurações.
- Ao escolher uma conta em um **lançamento** ou **recorrência** novos, a forma de pagamento muda sozinha para a padrão daquela conta. Dá para trocar na hora; ao editar um lançamento existente nada é alterado.
- O Telegram e o chat ("gastei 30 no mercado pela Nubank") usam a forma da conta citada quando a mensagem não diz a forma. Recorrências criadas sem forma e acertos com pessoas também seguem a conta (acertos nunca usam Crédito).
- Se a forma da conta for arquivada, vale de novo o padrão geral. O card da conta mostra "paga com …".
- Migração automática: nova coluna `accounts.default_payment_method_id`.
- **276 testes aprovados.**

## 1.8.5 — agrupar compras do banco em um lançamento seu

Para quem lança, por exemplo, tudo o que consumiu num rolê como um único lançamento:

- **Sugestões de agrupamento:** o comparador mostra lançamentos seus que parecem ser a soma de várias compras do banco: soma exata em até 3 dias, ou aproximada no mesmo dia e na madrugada seguinte (quando parte foi paga fora do cartão). Cada compra sugerida tem uma caixinha para desmarcar o que não fez parte; a soma e a diferença são atualizadas na hora.
- **Agrupamento manual:** marque "agrupar" nas linhas "Só no Nubank" e escolha o lançamento do Luca que as representa.
- **O Luca lembra:** agrupamentos confirmados ficam salvos (tabela `reconciliation_links`) e valem nas próximas comparações. "Desfazer agrupamento" remove.
- **Agrupamento nunca é automático:** numa noite com muitas compras pequenas, sempre há alguma combinação que fecha um valor redondo por coincidência. Antes, o "date" de 5 compras era agrupado sozinho; agora aparece como sugestão de **soma exata** para confirmar uma vez.
- **Valores quase iguais** (até 1% ou R$ 2, mínimo de 10 centavos) com data próxima são pareados mesmo com nomes diferentes, com o aviso "valor diferente" (ex.: Airbnb R$ 83,35 no banco e R$ 83,34 no Luca).
- A explicação da diferença mostra os grupos e pares com valor diferente, e continua chegando a "diferença sem explicação: R$ 0,00".
- **"Ver fatura" com botões "‹ Anterior" e "Próxima ›"** para pular entre faturas sem mexer no seletor de mês.
- **274 testes aprovados.**

## 1.8.4 — corrigir divergências direto da comparação com o CSV

- Quando uma compra foi cobrada pelo banco em uma fatura, mas está no Luca com data da fatura anterior (por exemplo, cadastrada em 16/11 e cobrada em 17/11, com fechamento no dia 17), o resultado da comparação mostra o botão **"Mudar para 17/11"**. Um clique ajusta a data e a compra passa para a fatura certa.
- Lançamentos que existem só no Luca ganharam o botão **"Excluir"** (com confirmação), útil para remover "acertos" criados para compensar essas diferenças.
- Depois de cada correção, o "Ver fatura" e a comparação são atualizados automaticamente.
- **273 testes aprovados.**

## 1.8.3 — comparação com o CSV do banco muito mais precisa e faturas sem sobreposição

### Comparar CSV (Minhas contas → Ver fatura)

O comparador exigia a mesma data e o mesmo valor. Como o banco usa datas e nomes diferentes, quase nada batia. Agora (novo módulo `app/reconciliation.py`):

- **O valor é a âncora**; data, nome e número da parcela só desempatam. Compras comuns podem estar até 5 dias deslocadas (o banco lança depois); parcelas e assinaturas, que o banco lança no início do ciclo, podem estar em qualquer data da fatura.
- **Nomes diferentes** ("Apple.Com/Bill" × "iCloud", "Glx*Studio Barbearia" × "Barbeiro") deixam de impedir a correspondência.
- **Soma de várias compras:** um lançamento do Luca igual à soma de várias linhas do banco (ou o contrário) é reconhecido, por exemplo, um "date" de R$ 226,25 = 5 compras.
- **Recorrência já cobrada:** quando o banco já cobrou uma recorrência que no Luca ainda está prevista, a linha aparece como "Recorrência já cobrada".
- **Avisos úteis:** parcela com número diferente ("4/12 no banco e 3/12 no Luca"), datas diferentes e compra lançada no Luca na fatura anterior (com a data sugerida).
- **Valores repetidos** (dois iFood de R$ 12,99) são pareados em ordem de data.
- **Explicação da diferença:** o resultado mostra por que o total do banco é diferente do total do "Ver fatura" (só no banco, só no Luca, previstos ainda não cobrados, saldo inicial) e a **diferença sem explicação**, que deve ser R$ 0,00.
- Linhas do CSV fora do ciclo passam a ser contadas e informadas, em vez de descartadas em silêncio.

### Faturas sem sobreposição

- **Corrigido:** o "Ver fatura" incluía o dia do fechamento em **duas** faturas, e as compras desse dia apareciam na fatura que fechava e na seguinte. Agora, como no Nubank ("melhor dia de compra"), **a compra feita no dia do fechamento entra só na fatura seguinte**: a fatura vai do fechamento anterior até a véspera do fechamento. Os cards de resumo, a agenda e o comparador usam a mesma regra.
- O total do "Ver fatura" mostra a conta completa: "lançado + recorrências previstas".
- **272 testes aprovados** (novos: `tests/test_reconciliation.py`, com um extrato real anonimizado).

## 1.8.2 — fatura paga não fica mais como "fatura atual"

- **Corrigido:** depois que a fatura fechada era paga, ela continuava aparecendo como "Fatura atual" com R$ 0,00 até passar o dia do vencimento. Agora, quando a fatura fechada está quitada (ou não teve compras), o Luca mostra a fatura que está aberta. Pagamento parcial mantém a fatura fechada em destaque com o valor que falta.
- O card mostra a situação: **Fatura fechada** (já fechou e aguarda pagamento: "vence em… · fechou em…") ou **Fatura aberta** (ainda recebe compras: "fecha em… · vence em…"). "Próximas faturas" virou **Faturas seguintes**, com a quantidade de faturas e o próximo vencimento.
- "Ver fatura", a agenda dos próximos 30 dias, o alerta de vencimento e o `/credito` do Telegram seguem a mesma regra; o alerta de vencimento só aparece para fatura fechada e não paga.
- **Testes que dependiam do calendário:** 6 testes com datas fixas (novembro/dezembro de 2026) ou que falhavam nos últimos dias de cada mês passaram a usar uma data congelada (`freeze_today` em `tests/conftest.py`). Um deles já falhava hoje. A suíte foi verificada simulando datas até 2028. **265 testes aprovados.**

## 1.8.1 — revisão de layout em todas as telas

Todas as páginas e janelas foram medidas automaticamente em quatro tamanhos de tela (notebook 1366×768, tablet, celular comum e celular de 320px) e corrigidas:

- **Pagar fatura do cartão:** os campos ficavam desalinhados porque um rótulo longo quebrava em duas linhas, e no celular o texto do botão saía para fora. Rótulos agora são "Fatura de qual conta" e "Pago com qual conta", com a explicação no subtítulo; o botão é "Registrar pagamento".
- **Menu lateral sem rolagem:** em notebooks com 768px de altura, "Configurações" ficava abaixo da tela e não havia como chegar nele (no celular pequeno, também "Relatórios"). O menu ficou mais compacto em telas baixas e passa a rolar quando necessário.
- **Próximas faturas no celular:** a coluna Valor ficava escondida; agora vencimento e valor aparecem sempre.
- **Configurações no celular:** importação de CSV, botão da documentação e campo de nova forma de pagamento saíam da tela. O campo de nova forma de pagamento ganhou o visual dos demais campos.
- **Celular pequeno:** botão Sair, avisos da Visão geral, lista de categorias e agenda não saem mais da tela; o título da página reduz o tamanho em vez de quebrar a palavra.
- **Tablet:** painéis da Visão geral em uma coluna e nomes de contas sem corte.
- Botões do rodapé das janelas podem quebrar linha; seletor de arquivo com o mesmo visual dos botões.
- Teste automático impede que rótulos longos demais voltem aos formulários de duas colunas. **260 testes aprovados.**

## 1.8.0 — agenda financeira, alertas e revisão completa

### Novidades

- **Pontos de atenção na Visão geral:** conta negativa, limite mensal a partir de 80%, fatura vencendo em até 5 dias, fatura anterior em aberto, acerto com pessoa atrasado e recorrência parada por estar ligada a uma conta arquivada. Cada aviso abre a tela onde se resolve.
- **Próximos 30 dias:** lançamentos com data futura, recorrências, faturas do cartão e acertos com vencimento, em ordem de data.
- **Saldo previsto no fim do mês:** saldo de hoje + entradas − saídas previstas (recorrências, lançamentos agendados e faturas). Acertos com pessoas aparecem na agenda, mas ficam fora da estimativa.
- **Aviso de limite ao registrar despesa** (painel, chat e Telegram): "Você já usou 85% do limite de Mercado" ou "Limite ultrapassado".
- **Telegram: comando /agenda** com vencimentos, previsão e alertas. Recusas de validação agora mostram o motivo ("a conta ainda tem saldo…") em vez de um erro genérico, e transferências que deixam a origem negativa trazem aviso.
- **Instalável no celular:** manifesto e ícones para "Adicionar à tela inicial" (Android e iPhone).
- Formulário de lançamento avisa que **Receita no Crédito** é estorno do cartão e não entra no saldo da conta.

### Correções

- **Interpretador de frases:**
  - transferências seguem as preposições ("mandei 100 pra Revolut da Caixa" agora é Caixa → Revolut);
  - "transferi 100 pra Caixa" usa a conta padrão como origem;
  - "guardei/apliquei 200 na Reserva" vira transferência para a conta de poupança ou investimento;
  - compra parcelada sem dizer "crédito" passa a ser no crédito (antes falhava ao salvar);
  - "estorno/cashback" é receita;
  - descrições sem sobras ("pro joão" → "joão", "do condomínio" → "condomínio", "almoço dia 10" → "almoço");
  - "posto" classificado como Veículo.
- **Editar lançamento com conta, categoria ou forma de pagamento arquivada** falhava (erro interno ou recusa). Agora o formulário mostra o valor arquivado e permite alterar os demais campos.
- **Celular:** valores dos cards do painel não são mais cortados ("R$ 5.78…") e os títulos do menu recolhido não vazam sobre o conteúdo.
- Erros inesperados agora são registrados no log com a rota e mostram uma mensagem clara, em vez de "Erro 500".
- Recorrências recusam categoria ou descrição vazias; movimentos de meta recusam datas inválidas; prévias expiradas do Telegram são limpas.
- **258 testes automatizados aprovados** (20 novos em `tests/test_v18.py` e `tests/test_parser_v18.py`).

## 1.7.9 — acabamento da tela de contas e lançamentos

- **O tipo da conta pode ser alterado** na edição (conta corrente, poupança, carteira, investimento, outro). O saldo e o histórico não mudam. Cartões antigos continuam com tipo fixo.
- **Arquivar conta** virou um ícone no canto superior direito do card; saiu do rodapé.
- **Espaçamento do formulário de conta** revisado; o endereço dos arquivos de estilo mudou, então o navegador carrega o visual novo sem precisar limpar o cache.
- **Dividir lançamento entre categorias removido da interface.** Divisões já existentes continuam valendo nos relatórios e limites, e a API foi mantida.

## 1.7.8 — contas mais claras, transferências visíveis e revisão de textos

### Funcionalidades que faltavam

- **Transferências e pagamentos de fatura agora aparecem em Lançamentos**, no painel "Transferências e pagamentos de fatura", e podem ser **excluídos** (antes só dava para criar, sem ver nem desfazer). O painel segue o filtro de conta e período e some quando há filtro de tipo, categoria, forma de pagamento ou texto. Excluir devolve os saldos e a dívida do cartão ao que eram. Novo endpoint `DELETE /credit-payments/{id}`.
- **Metas podem ser arquivadas** pelo botão × no card (a API já existia, a tela não oferecia).
- **Exportação de CSV com filtros:** em Lançamentos, "Exportar lista (CSV)" baixa exatamente o que está na lista; em Relatórios, "Exportar mês (CSV)" baixa o mês selecionado (antes baixava tudo, sem avisar). O nome do arquivo inclui a conta quando filtrada.
- **Botão "Lançamentos" em cada conta**, que abre a lista já filtrada pela conta, em todo o período.
- **Edição de contas:** o saldo inicial agora é salvo (antes a tela dizia "atualizado" sem gravar). Nome e "conta padrão" também são salvos. A API recusa campos desconhecidos.
- **Aviso de saldo negativo** quando uma transferência deixa a conta de origem negativa.

### Textos e organização

- Formulário de conta em três seções: **1 · Dados da conta** (nome, tipo, saldo inicial da conta), **2 · Cartão de crédito desta conta** (opcional: fechamento e vencimento) e **3 · Preferências**. O tipo fica bloqueado na edição, com explicação. O botão "Fatura" dos cards virou "Editar".
- "Quitar compras no crédito" virou **Pagar fatura do cartão**, com campos e mensagens reescritos.
- "Orçamento" virou "limite" em todas as mensagens, para combinar com "Limites mensais".
- "Pagamento" virou "Forma de pagamento" na tela de recorrências.

## 1.7.7 — revisão geral: segurança, robustez e conveniências

### Correções

- **Convite não é mais "queimado" por um erro de cadastro.** Se a pessoa convidada errar (senha curta, e-mail já cadastrado), o convite de uso único volta a ficar disponível para uma nova tentativa.
- **Vincular o Telegram a partir de outra conta do Telegram** agora funciona. Antes, o Luca respondia "vinculado", mas mantinha o vínculo antigo.
- **Uma recorrência com problema não bloqueia mais as outras.** Se a forma de pagamento de uma recorrência fosse arquivada, nenhuma recorrência do perfil era gerada. Agora cada regra é processada isoladamente; a forma arquivada cai para o tipo equivalente e regras de contas arquivadas aguardam a restauração da conta.
- **Lançamento com forma de pagamento arquivada voltou a ser editável** (descrição, categoria, observações etc.). Só uma forma *recém-escolhida* precisa estar ativa.
- **Edição de lançamentos validada.** Valor, data, descrição, categoria e tipo inválidos retornam uma mensagem clara em vez de erro interno — uma data inválida gravada podia quebrar o resumo e as faturas. Trocar apenas o tipo da forma (ex.: Débito → Pix) atualiza também o vínculo da forma de pagamento.
- Uma parcela isolada não pode mais ser convertida em receita ou em forma diferente de Crédito, o que deixava o parcelamento inconsistente.
- **Importação de CSV** não falha mais com erro interno: linhas com valor ou data inválidos são apontadas pelo número da linha e nada é importado até o arquivo estar correto. Aceita datas `dd/mm/aaaa`, `receita`/`despesa` e formas em português (`débito`, `dinheiro`...). A exportação grava o valor exato em centavos.
- Configurações com identificadores inválidos e edição de compromissos com campos nulos retornam 422 em vez de erro interno. O envio de áudio pelo painel não carrega mais arquivos acima do limite na memória.

### Segurança

- **Limite de tentativas de login:** após 8 senhas erradas em 15 minutos para o mesmo e-mail e origem, novas tentativas são recusadas temporariamente. O tempo de resposta não revela mais se um e-mail possui cadastro.
- **Troca de senha** em Configurações → Senha de acesso. Os outros dispositivos conectados são desconectados.
- **Administradores podem desativar e reativar perfis** em Configurações → Usuários e convites. Os dados são preservados e o acesso é encerrado imediatamente. O último administrador ativo e o próprio usuário não podem ser desativados.
- Cabeçalhos `X-Content-Type-Options`, `X-Frame-Options` e `Referrer-Policy` em todas as respostas.

### Melhorias

- **Backup automático diário** de todos os perfis em `data/backups/`, mantendo os últimos 7 dias (`LUCA_BACKUP_KEEP`; `0` desativa).
- **Limites mensais: "Copiar do mês anterior"** repete os limites sem sobrescrever os que já existem no mês.
- **Fuso horário em servidores Linux:** defina `TZ=America/Sao_Paulo` no `.env` para que "hoje", vencimentos e recorrências sigam o seu calendário.
- **232 testes automatizados aprovados** (13 novos em `tests/test_hardening.py`).

## 1.7.6 — integração de acertos com lançamentos bancários

- Registrar um pagamento ou recebimento parcial/total em **Devendo / A receber** agora cria automaticamente a despesa/receita correspondente em **Lançamentos**.
- O painel permite escolher a conta, a forma de pagamento e a data efetiva da movimentação. Cartões de crédito e a forma Crédito são excluídos desse fluxo para que a baixa represente dinheiro recebido ou pago. A criação automática pode ser desmarcada quando a movimentação já foi lançada manualmente.
- A operação é atômica: a baixa e o lançamento são gravados juntos ou nenhum dos dois é persistido. O histórico vincula cada baixa a uma única movimentação.
- Pagamentos futuros são registrados com data futura e só afetam o saldo na data indicada, preservando o cálculo de saldo realizado.
- Lançamentos vinculados protegem valor, tipo, conta, forma de pagamento e data contra edição/exclusão direta. No histórico de acertos, a ação **Desfazer baixa** remove a baixa e sua movimentação vinculada em conjunto, reabrindo o saldo pendente.
- Telegram usa a conta padrão do perfil e confirma a criação do movimento; o painel permite selecionar uma conta específica.
- Migração aditiva adiciona `friend_settlements.transaction_id` e seu índice único parcial. Baixas antigas permanecem sem vínculo e não geram lançamentos retroativos, evitando duplicidades.

## 1.7.5 — projeção contínua de recorrências nas faturas

- Recorrências ativas com forma de pagamento Crédito agora são projetadas em todas as ocorrências dos próximos 12 ciclos de cada cartão, respeitando frequência semanal, mensal ou anual e os dias originais de ancoragem.
- A projeção é somente leitura: não avança a próxima data cadastrada e não cria lançamentos ou ocorrências no banco.
- A tela “Ver fatura” calcula todas as ocorrências da regra dentro do ciclo selecionado, mesmo quando a próxima data registrada está em um mês anterior.
- Quando existe um lançamento real/manual compatível por data, valor, forma de pagamento e descrição, ele substitui a previsão para evitar duplicidade.
- Pausar ou desativar uma recorrência remove as projeções futuras; alterar o valor atualiza apenas as próximas previsões, preservando lançamentos históricos. Recorrências em Pix/Débito não entram nas faturas.
- Pagamentos e estornos reduzem dívidas já lançadas, não previsões de cobranças que ainda não aconteceram.
- O resumo das contas mostra quantas parcelas e previsões recorrentes compõem cada ciclo, e informa que o total comprometido considera os próximos 12 ciclos projetados.
- **218 testes automatizados aprovados**, incluindo previsão de janeiro/2027 com R$ 347,33 em compras/parcelas + R$ 330,71 em recorrências = R$ 678,04.

## 1.7.4 — frases rápidas para acertos pelo Telegram

- Adicionadas as expressões “Cobrar R$ 80 do João”, “Cobrar 80 João”, “João me devendo R$ 80” e “Pagar R$ 50 para João”.
- Mantida a prévia com confirmação obrigatória antes de criar compromissos.
- Melhorada a extração do nome da pessoa quando o valor aparece antes ou depois do nome.
- Atualizados os exemplos de `/ajuda`, `/start`, versão do aplicativo e cache de arquivos estáticos.
- Nenhuma migração de banco de dados necessária.

## 1.7.3 — cadastro guiado de acertos pessoais pelo Telegram

- Adicionado o comando `/novoacerto` (também `/acerto` e `/novodevendo`) para cadastrar valores a receber ou a pagar por um fluxo guiado: direção, pessoa, valor/motivo e dados opcionais de vencimento/lembrete.
- O fluxo mostra uma prévia e exige confirmação antes de criar o compromisso. `/cancelar` encerra o assistente sem gravar dados; o estado temporário expira após 20 minutos e é armazenado isoladamente no banco de cada perfil.
- `/devendo` agora apresenta os compromissos abertos individualmente, com saldo pendente e vencimento, além de botões para iniciar um acerto a receber ou a pagar.
- O menu de comandos do Telegram inclui `novoacerto`; a ajuda documenta exemplos de criação e baixa de compromissos.
- O cadastro de acertos continua no livro auxiliar de pessoas (`friend_entries`/`friend_settlements`), sem alterar automaticamente saldos bancários ou classificar o mesmo valor como receita/despesa. Recebimentos e pagamentos parciais continuam com confirmação e validação de saldo.
- Adicionada tabela de estado temporário do assistente guiado por perfil, criada de forma aditiva e com expiração automática.
- **214 testes automatizados aprovados**, incluindo criação a receber/a pagar, confirmação, cancelamento, expiração do rascunho e validação de vencimento.
- **Testes automatizados específicos para os fluxos a receber, a pagar, confirmação, cancelamento e atalhos em `/devendo`.**

## 1.7.2 — aprendizagem de categorias e filtro por forma de pagamento

- O histórico financeiro agora oferece filtro por forma de pagamento, incluindo métodos personalizados cadastrados pelo usuário.
- Os endpoints de listagem simples e paginada aceitam `payment_method_id`; métodos padrão também encontram lançamentos legados sem referência de método, e a migração preenche as referências padrão ausentes.
- O assistente do painel e do Telegram consulta o histórico do próprio perfil por descrição de estabelecimento normalizada e sugere a categoria já utilizada anteriormente. A prévia informa quando a classificação veio do histórico.
- Categorias corrigidas pelo usuário no painel ou escolhidas manualmente na prévia do Telegram passam a ser preferências explícitas por estabelecimento, armazenadas no banco isolado daquele perfil.
- Categorias explicitamente indicadas na mensagem têm prioridade sobre a aprendizagem. Histórico ambíguo não é usado para adivinhar, e lançamentos divididos por categorias não contaminam a aprendizagem do estabelecimento.
- Adicionados índices para consultas do filtro de pagamento e para a leitura do histórico de classificação.
- Migração aditiva cria a tabela de preferências de categoria e preserva todos os lançamentos existentes.
- **208 testes automatizados aprovados.**

## 1.7.1 — parcelamentos simplificados

- Simplificado o cadastro de compras parceladas: o usuário informa apenas a quantidade total de parcelas e escolhe se o valor digitado representa o total da compra ou o valor de cada parcela.
- Novas compras parceladas sempre são geradas de 1/N até N/N. O formulário não exibe nem envia campos de próxima parcela ou parcelas restantes.
- O backend deixou de aceitar a criação manual de cronogramas parciais. O fluxo de criação é consistente no painel e nos lançamentos confirmados pelo Telegram.
- Grupos antigos que já estão gravados com numeração posterior (por exemplo, 5/12 a 12/12) não são renumerados. Ao editar um grupo legado, o Luca identifica a sequência existente pelo próprio histórico.
- O valor total é dividido em centavos de forma exata; o valor por parcela multiplica pela quantidade informada.
- A API também rejeita os campos antigos de próxima parcela e parcelas restantes para novos cadastros, em vez de criar um cronograma parcial por engano.
- Nenhuma migração de dados é necessária.
- **198 testes automatizados aprovados.**

## 1.7.0 — evolução da experiência e controle financeiro

- Histórico paginado com filtro por categoria e navegação entre páginas.
- Lançamentos podem ser divididos entre categorias sem alterar o movimento bancário; relatórios e limites consideram as partes.
- Recorrências podem ser pausadas e reativadas sem perder a configuração.
- Fechamento mensal com checklist e observações salvas por período.
- Formulário de lançamento mais enxuto: parcelamento e saldo inicial ficam em opções avançadas.
- Importação CSV protegida contra reimportação acidental do mesmo arquivo na mesma conta.
- Endpoints de detalhe e grupo de parcelas não dependem do limite das 1.000 movimentações mais recentes.
- Filtros por categoria e texto também encontram partes de lançamentos divididos.
- **196 testes automatizados aprovados.**
- Mantida a duplicação segura de lançamento e a compatibilidade com os perfis existentes.

## 1.6.16 — duplicação segura de lançamentos e revisão de simplicidade

- A lista de lançamentos oferece a ação **Duplicar**. Ela abre o formulário preenchido para revisão e grava uma nova movimentação somente após o usuário salvar.
- A cópia recebe a data de hoje por padrão, preserva descrição, valor, categoria, conta, forma de pagamento e observações, e nunca altera o original.
- Ao duplicar uma parcela, somente o valor daquela parcela é copiado como lançamento simples; o grupo original e as demais parcelas não são replicados. O usuário pode configurar um novo parcelamento antes de salvar.
- Saldos iniciais consolidados de fatura não oferecem a ação de duplicar, evitando transformar uma dívida inicial em uma compra nova acidentalmente.
- Removida do `.env.example` a opção `LUCA_ACCESS_PASSWORD`, que não era consumida pelo código e poderia sugerir uma camada de proteção que não existia. O login normal por perfil permanece inalterado.
- Incluído um relatório de revisão geral com recomendações para agrupar a navegação, simplificar formulários e manter integrações opcionais fora do fluxo financeiro principal. Nenhuma funcionalidade financeira existente foi removida.
- **186 testes automatizados aprovados.**

## 1.6.15 — recorrências visíveis no detalhe da fatura
- A tela “Ver fatura” inclui a próxima ocorrência das recorrências ativas com forma de pagamento Crédito quando a data cai dentro do ciclo selecionado.
- Recorrências previstas aparecem com a identificação “PREVISTO” e entram no total da fatura. Quando a ocorrência é gerada ou lançada manualmente no mesmo dia e valor, a previsão é removida para evitar duplicidade.
- A lista de recorrências passa a exibir a forma de pagamento, facilitando identificar quais regras devem compor o cartão.
- A fatura do Luca continua sendo uma previsão baseada nos registros; o valor oficial é o exibido pelo emissor e deve ser conciliado.

## 1.6.14 — resumo de crédito por ciclo de fatura
- A área Minhas contas substitui os indicadores confusos de dívida anterior e crédito por mês de calendário por Fatura atual, Próximas faturas e Total comprometido.
- Os valores passam a respeitar o dia de fechamento e o vencimento configurados em cada conta/cartão. Saldo inicial de fatura entra na fatura atual como valor consolidado.
- Próximas faturas são discriminadas por data de fechamento e vencimento. A próxima ocorrência de recorrências ativas no crédito também entra na previsão e é substituída pelo lançamento real quando gerada, sem duplicidade. Eventuais faturas anteriores não quitadas continuam no total comprometido e aparecem em um aviso explicativo, sem ocupar um indicador separado.
- A tela de detalhes da fatura inclui o saldo inicial consolidado; a prévia de conciliação também o considera no total do Luca sem tratá-lo como compra individual não conciliada.

## 1.6.13 — recorrências automáticas, parcelamentos restantes e conciliação de fatura

- Parcelamentos agora separam o total original do contrato, a próxima parcela efetiva e a quantidade de parcelas não pagas que serão cadastradas. A edição reconstrói apenas o cronograma restante, preservando o índice original da parcela.
- O formulário aceita tanto o valor total da compra quanto o valor de cada parcela. O modo de valor total distribui centavos pela quantidade original, sem dividir apenas pelo saldo restante.
- Recorrências são geradas automaticamente ao iniciar e verificadas a cada minuto. Uma tabela de ocorrências com unicidade por regra/data garante idempotência e permite recuperar vencimentos perdidos enquanto o app estava desligado. Regras mensais/anuais preservam o dia original mesmo após fevereiro ou meses curtos.
- Lançamentos legados com a descrição exata `Fatura atual`/`Saldo inicial de fatura`, no crédito e em `Dívidas e financiamentos`, são classificados como saldo inicial. Continuam na dívida do cartão, mas ficam fora das despesas de consumo e dos relatórios por categoria.
- Contas bancárias comuns aceitam dia de fechamento e vencimento do cartão vinculado. A tela de fatura exibe o ciclo configurado, incluindo o dia do fechamento anterior como início do período (ciclo 17 a 17).
- Adicionada prévia de conciliação do CSV Nubank (colunas `date`, `title`, `amount`) com correspondência por data/valor, identificação de divergências e atalhos para cadastro/conferência. A comparação é somente leitura e não importa nem exclui registros automaticamente.
- Guia de atualização documenta as sequências de parcelas que aparecem no CSV fornecido e reforça que grupos antigos não são reescritos automaticamente.
- **179 testes automatizados aprovados.**

## 1.6.12 — valor mensal das parcelas e composição correta do crédito futuro

- O campo de valor em novos parcelamentos passou a representar o **valor de cada parcela**. Exemplo: R$ 124,16 em 12 vezes gera 12 parcelas de R$ 124,16 (total de R$ 1.489,92). A tela mostra o total calculado antes de salvar.
- O interpretador de linguagem mantém a distinção: frases como “compra de R$ 1.500 em 5 parcelas” tratam o valor como total da compra; frases como “5 parcelas de R$ 300 cada” tratam o valor como parcela mensal.
- O resumo de crédito agora inclui compromissos parcelados futuros mesmo quando a primeira data de parcela ainda não chegou. A parcela com data no mês atual aparece em “Crédito deste mês”; meses seguintes aparecem em “Parcelas futuras”. Lançamentos futuros sem parcelamento continuam fora do saldo realizado.
- A edição de uma compra parcelada agora permite alterar a compra inteira de uma vez: valor por parcela, quantidade, descrição, categoria, conta, pagamento e data inicial. As linhas mensais são reconstruídas mantendo seus identificadores sempre que possível.
- Corrigido o caso de uma compra criada com valor mensal tratado como valor total e dividida indevidamente pela quantidade de parcelas. Compras antigas não são alteradas automaticamente; abra uma parcela do grupo, edite a compra inteira e informe o valor mensal correto.
- Adicionados testes para o exemplo Sócio Furacão (12x de R$ 124,16), data inicial futura no mês, distribuição de meses, atualização de grupo e FIFO de pagamentos.

## 1.6.11 — composição do crédito pendente

- A área “Minhas contas” agora separa o crédito pendente em meses anteriores em aberto, compras/parcelas com data neste mês, parcelas futuras e total restante.
- O total continua incluindo toda a dívida efetiva ainda não quitada, inclusive parcelas dos próximos meses de compras cujo primeiro vencimento já chegou. Compras com data futura que ainda não começaram não entram na dívida atual.
- Pagamentos de crédito e estornos reduzem os itens mais antigos primeiro (FIFO), para que a divisão por mês feche com o total restante.
- O resumo mostra a quantidade de parcelas futuras ainda pendentes e a quantidade de compras/parcelas com data no mês atual.
- A interface explica que a divisão utiliza as datas registradas nas compras/parcelas; não é uma fatura importada do emissor.
- Incluídos testes para parcelamentos entre meses, pagamentos parciais, alocação de pagamentos, cartões do modelo antigo e reconciliação entre os subtotais e a dívida total.

## 1.6.10 — interpretação de valores falados com centavos
- Corrige valores ditados como “40 reais, 25 centavos” e “40 reais e 25 centavos”, inclusive quando o Whisper usa vírgula como pausa.
- Reconhece centavos numéricos ou escritos por extenso e remove a expressão monetária completa da descrição.
- Mantém a prioridade de métodos de pagamento explicitamente mencionados na mensagem sobre a forma padrão cadastrada.

## 1.6.10 — saldos realizados até a data atual
- Saldos bancários e de cartões deixam de considerar lançamentos, transferências e pagamentos com data futura.
- Compras parceladas no crédito passam a compor a dívida total quando a primeira parcela chega à data de competência; as parcelas seguintes continuam no planejamento e nas faturas dos meses correspondentes.
- O resumo de crédito pendente desconsidera compras ainda não efetivadas e pagamentos futuros.
- Resultado do mês no painel, relatórios usados pelo painel, tendência e gastos dos limites mensais usam valores realizados até hoje.
- Liquidações de acertos entre pessoas com data futura não reduzem o saldo antes do dia informado. Esses valores também ficam reservados para evitar compromissos acima do total original.
- Relatórios mensais completos continuam podendo incluir movimentações futuras quando consultados sem `realized_until`, preservando a visão de planejamento.
- O assistente também usa valores realizados até hoje nas consultas de saldo e gastos por categoria.
- Contas com movimentações ou recorrências futuras não podem ser arquivadas até que esses registros sejam cancelados ou ajustados.
- 164 testes automatizados aprovados, incluindo salário futuro, transferências futuras, pagamentos de crédito agendados, parcelas e liquidações futuras de acertos.

## 1.6.8 — últimas movimentações sem lançamentos futuros
- O cartão "Últimas movimentações" no painel agora consulta somente transações com data até hoje.
- O limite de seis itens é aplicado depois do filtro de data, garantindo que lançamentos futuros não ocupem espaço no resumo.
- A tela completa de lançamentos continua permitindo consultar datas futuras, úteis para parcelas e registros programados.
- Nenhuma alteração no banco de dados ou migração necessária.
- Adicionado teste de regressão para o filtro da dashboard.

## 1.6.7 — identidade visual Luca no aplicativo e no Telegram

- A marca fornecida foi incorporada ao painel: ícone na navegação lateral, avatar da área “Falar com Luca”, tela de login e favicon.
- Os arquivos da marca foram incluídos em `app/static/` e `branding/`, com um JPG quadrado otimizado para a foto do bot.
- Na primeira conexão do bot, o Luca usa o método oficial `setMyProfilePhoto` da Bot API para enviar a foto de perfil. O envio é repetido somente se o arquivo da imagem mudar; um marcador local evita uploads em toda inicialização.
- A sincronização da foto é best-effort: se a API não aceitar a atualização ou a rede falhar, o painel e o bot continuam iniciando normalmente.
- `TELEGRAM_PROFILE_PHOTO_ENABLED=0` desativa a sincronização; `TELEGRAM_PROFILE_PHOTO_PATH` permite apontar para outra imagem JPG.
- O arquivo original da logo foi preservado em `branding/luca-logo-original.png`.

## 1.6.6 — nova prévia no fim da conversa após editar pelo Telegram

- Depois de corrigir qualquer campo de um lançamento pendente, o Luca envia uma **nova mensagem completa** com todos os dados atualizados e os botões Confirmar, Editar e Cancelar. O usuário não precisa voltar à mensagem antiga para encontrar o lançamento revisado.
- A prévia anterior permanece no histórico como referência, mas o Luca tenta remover seus botões antes de atualizar o identificador da prévia ativa. Assim, a ação mais recente fica sempre no fim da conversa e botões antigos deixam de ser usados por engano.
- Aplicado o mesmo comportamento ao editar por texto (valor, descrição, data, parcelas e observações) e ao escolher opções (categoria, conta e forma de pagamento).
- Removidas mensagens de confirmação redundantes que apareciam depois do cartão atualizado e empurravam a prévia para cima.
- Adicionados testes de regressão para confirmar que a mensagem mais recente contém o lançamento completo, os botões atuais, o novo `preview_message_id`, que a prévia anterior perde os botões e que nenhuma transação é criada antes da confirmação.
- **152 testes automatizados aprovados.**

## 1.6.5 — confirmação visível ao editar lançamentos pelo Telegram

- Depois de alterar valor, descrição, data, parcelas ou observações, o Luca continua atualizando a prévia original e agora também envia uma resposta explícita confirmando que a alteração foi aplicada.
- A mesma confirmação visível é enviada após escolher categoria, conta ou forma de pagamento nos botões de edição.
- A resposta deixa claro que a prévia foi atualizada e que o lançamento ainda precisa ser confirmado; nenhuma alteração é gravada nas tabelas financeiras nesta etapa.
- Adicionado teste integrado cobrindo o fluxo real: prévia → callback `editfield` → mensagem de texto `500` → atualização do payload → resposta de confirmação, sem criar uma transação antes de confirmar.

## 1.6.4 — isolamento do transporte de áudio e restauração do timeout

- Restaurado o timeout de leitura do método Telegram `getFile` para 30 segundos, igual ao comportamento anterior à v1.6.3. O timeout reduzido para 12 segundos foi removido porque gerava falhas desnecessárias em conexões mais lentas.
- Criado um pool HTTPX separado para `getFile` e download de mídia. O polling longo (`getUpdates`) e as mensagens de texto usam outro pool, evitando que áudio e long polling disputem as mesmas conexões.
- Mantidas três tentativas idempotentes de `getFile`; se todas falharem, a fila persistente agenda nova tentativa com backoff.
- O instalador automático de áudio continua limitado a faster-whisper/PyAV/CTranslate2 e não altera o transporte HTTP do Telegram.
- Adicionados testes para timeout de 30 segundos e isolamento entre o pool de áudio e o pool de polling.
- Sem alteração de esquema ou migração do banco de dados.

## 1.6.1 — preparação automática do áudio

## 1.6.3 — fila Telegram separada para texto e áudio

- Separados os workers da caixa de entrada: mensagens de texto, comandos e callbacks são processados independentemente dos áudios. Um `getFile` lento não bloqueia as mensagens digitadas que chegam depois.
- A fila agora registra o tipo de atualização (`general` ou `audio`) e migra as linhas existentes automaticamente. Cada worker processa sua própria fila persistente.
- Uma mensagem em espera de retentativa não bloqueia outros itens prontos do mesmo tipo; o Luca tenta o próximo item e volta ao anterior no horário programado.
- `getFile` usa timeout menor e retentativas controladas; download de mídia tem uma retentativa imediata, e falhas temporárias voltam à fila com espera progressiva.
- Os bancos de perfil fazem uma verificação idempotente das colunas de `pending_actions` antes de processar mensagens e callbacks. Isso corrige perfis restaurados ou antigos que ainda não tenham `source_update_id`, sem depender exclusivamente da migração geral na inicialização.
- Exceções no worker não encerram mais a thread de processamento; falhas ao atualizar o estado da fila são registradas e a lease é recuperada no reinício.
- Os logs de requisições HTTPX/HTTPcore deixaram de exibir URLs completas da Bot API, evitando que o token do bot apareça em logs normais.
- Testes para fila independente de texto/áudio, migração de `worker_kind`, auto-reparo da tabela de ações pendentes e timeout reduzido de `getFile`.
- **149 testes automatizados aprovados.**


- O serviço verifica automaticamente faster-whisper, CTranslate2 e PyAV antes de iniciar a API, usando o mesmo interpretador Python da instalação.
- Quando os pacotes de áudio estão ausentes ou incompatíveis, o serviço instala as dependências de `requirements-audio.txt`; PyAV permanece fixado em `>=11,<19` para evitar a incompatibilidade conhecida com faster-whisper.
- A preparação é executada também pela inicialização automática do Windows e por `iniciar_servico.bat`, pois todos iniciam `app.service`.
- Se a instalação falhar por rede ou dependência nativa, o Luca continua disponível para o painel e mensagens de texto; o erro fica no log e no endpoint `/assistant/audio/status`.
- O modelo Whisper não é baixado no boot: o endpoint informa se ele já está em cache e o modelo é baixado no primeiro áudio.
- `instalar_audio.bat` foi simplificado e agora chama o mesmo verificador/reparador idempotente usado pelo serviço.
- Adicionados testes para dependências ausentes, PyAV incompatível, falha de pip, cache do modelo e inicialização do serviço.

## 1.6.0 — recuperação de mensagens do Telegram

- Criada uma caixa de entrada persistente no banco central de perfis. Cada atualização retornada por `getUpdates` é gravada junto com o próximo offset, na mesma transação, antes de o polling confirmar o lote ao Telegram.
- Adicionado processamento em segundo plano, separado do polling, com ordem FIFO, estado por mensagem, tentativas, espera progressiva e recuperação de itens que estavam em processamento quando o serviço foi encerrado.
- O identificador `update_id` impede que lotes repetidos criem mensagens duplicadas na fila; atualizações já processadas pela versão anterior são reconhecidas durante a migração.
- No modo misto, mensagens de texto recuperadas só são registradas automaticamente quando a interpretação está completa e tem alta confiança. Mensagens ambíguas, comandos que alteram cadastros e áudios continuam exigindo confirmação.
- Ações pendentes originadas de mensagens recuperadas expiram em 7 dias, em vez de 15 minutos. Várias confirmações podem coexistir sem substituir uma à outra.
- Criado o comando `/fila` para consultar a situação das mensagens e `/reprocessar` para reenfileirar falhas do próprio usuário.
- Downloads de áudio com falha transitória voltam à fila com retentativa; erros permanentes são mantidos em estado de falha até correção e reprocessamento.
- Adicionadas as configurações `TELEGRAM_OFFLINE_THRESHOLD_SECONDS` e `TELEGRAM_RECOVERED_TEXT_MODE`.
- Limitação documentada: o Telegram conserva atualizações pendentes por até 24 horas. A caixa local só protege mensagens depois que elas são recebidas e persistidas pelo Luca.
- Nenhum lançamento ou dado de usuário é removido pela migração; as novas tabelas são criadas automaticamente no banco central e nos bancos de perfil.
- Adicionados testes para lotes acima de 100 atualizações, retomada após reinício, deduplicação, retentativas e espera do worker sem uso excessivo de CPU. **131 testes automatizados aprovados.**

## 1.5.0 — edição de recorrências e resumo por pessoa

- A tela de recorrências agora permite editar descrição, tipo, valor, categoria, conta, forma de pagamento, frequência e próxima data.
- Criada a rota `PATCH /recurring/{id}` com validação de conta, forma de pagamento e compatibilidade de cartão.
- O fechamento de modais agora exige que o ponteiro comece e termine no fundo do modal; arrastar para selecionar texto em campos não fecha o formulário.
- A área Devendo / A receber ganhou filtro por pessoa e um resumo individual com valores a receber, a pagar, saldo líquido e compromissos cadastrados.
- O resumo individual pode ser impresso ou salvo como PDF pelo navegador.
- A lista por pessoa também pode ser aberta clicando no nome na seção Saldo por pessoa.
- Ajustes responsivos no cabeçalho da área Devendo / A receber para evitar sobreposição dos textos e botões.
- Nenhuma tabela ou dado financeiro existente foi removido; sem migração de banco.
- 118 testes automatizados aprovados.

## 1.4.8 — compatibilidade do Whisper com PyAV

- Corrigida a incompatibilidade de dependências que fazia a transcrição falhar depois de carregar e decodificar o áudio: faster-whisper 1.2.1 chama `av.open(..., metadata_errors=...)`, argumento removido no PyAV 19.
- `instalar_audio.bat` agora instala `av>=11,<19`, em vez de atualizar PyAV sem limite de versão.
- O instalador valida a versão principal do PyAV e encerra com erro explícito se detectar PyAV 19 ou superior.
- O runtime verifica a compatibilidade antes de iniciar a transcrição e orienta a executar o instalador atualizado.
- `/assistant/audio/status` passa a informar `decoder.faster_whisper_compatible` e `decoder.compatibility_warning`.
- Nenhuma alteração no banco de dados.
- Testes de regressão para PyAV 19 e para o pin do instalador.

## 1.4.7 — dicionário de linguagem financeira pt-BR

- Criado `app/financial_language_pt_br.json`, catálogo versionado e editável, separado das regras do parser.
- O dicionário reúne 28 categorias (incluindo Outros), 889 expressões/sinônimos únicos de categoria, 63 aliases de intenção e 42 aliases de forma de pagamento.
- O parser agora carrega os grupos de intenção, meios de pagamento e categorias do JSON, em vez de manter todos esses termos embutidos em um bloco Python.
- A categorização passou a pontuar frases específicas acima de palavras genéricas, mantendo prioridades contextuais para Educação, Cuidados pessoais, Vendas, Salário, Rendimentos e Benefícios.
- A correspondência reconhece acentos, equivalência entre hífen e espaço e plurais comuns do português brasileiro, sem aceitar correspondência por substring.
- Termos ambíguos como “cartão”, “99” e “Inter” não devem ser interpretados isoladamente; nomes de contas continuam sendo resolvidos pelas contas cadastradas em cada perfil.
- “Vale-refeição” recebido é classificado como Benefícios; quando usado para pagar uma refeição, permanece em Alimentação.
- Foram acrescentadas categorias padrão ao seletor, incluindo Veículo, Serviços, Impostos e taxas, Tarifas e encargos, Dívidas e financiamentos, Seguros, Vendas, Reembolsos, Benefícios, Rendimentos e Presentes e doações.
- O banco recebe as novas categorias por `INSERT OR IGNORE` durante a inicialização; nenhuma tabela ou lançamento existente é removido.
- Suíte automatizada: 108 testes aprovados.

# Changelog

## 1.6.2 — edição de lançamentos no Telegram e migração de perfis existentes

- As prévias de receitas e despesas enviadas pelo Telegram agora incluem a opção **Editar** antes de confirmar.
- O menu de edição permite corrigir valor, descrição, categoria, conta, forma de pagamento, data, parcelas e observações. Categorias, contas e formas de pagamento são selecionadas entre os cadastros ativos do próprio perfil.
- As alterações são aplicadas somente à prévia pendente; nenhum lançamento é gravado até a confirmação. O botão Confirmar continua utilizando os dados revisados.
- A prévia original é atualizada no Telegram após uma correção, mantendo os mesmos botões de confirmação e cancelamento.
- Corrigida a migração das bases de usuários existentes: na inicialização, o Luca executa `init_db()` em cada banco individual antes de iniciar o worker do Telegram. Isso adiciona `source_update_id` e demais colunas pendentes a perfis criados em versões anteriores.
- A edição em andamento pode ser cancelada com `/cancelar_edicao`; outros comandos continuam disponíveis sem perder o campo selecionado.
- Adicionados testes para edição de campos, seleção de categoria/conta/pagamento, confirmação dos dados alterados, cancelamento de edição e migração de bancos antigos.
- 145 testes automatizados aprovados.


## 1.4.9 — transporte Telegram resiliente

- Migradas chamadas da Bot API e downloads de mídia de `urllib` para `httpx.Client` persistente, com pool keep-alive compartilhado.
- Timeouts explícitos de conexão, leitura, escrita e pool.
- Retry/backoff limitado para métodos idempotentes; `sendMessage` não é repetido para evitar duplicidade.
- `getFile` possui até três tentativas em falhas transitórias.
- Download de áudio usa streaming; valida o tamanho anunciado e descarta arquivo parcial/truncado antes do Whisper.
- `/telegram/status` mantém métricas recentes de sucesso/falha de API e falhas no pipeline de áudio, sem expor o token.
- Sem migração ou alteração de esquema SQLite.
- 112 testes automatizados aprovados com transporte HTTP simulado.

## 1.4.6 — cadastro Telegram e tolerância a falhas de áudio

- Corrigidas descrições nas mensagens compactas do Telegram: remove palavras isoladas de forma de pagamento quando reconhecidas como metadados, sem remover o motivo do lançamento.
- A categoria final anexada à frase passa a ser separada da descrição somente quando existe uma finalidade independente; mantém "mercado"/"alimentação" quando esse é o único motivo informado.
- Normalização ortográfica básica para descrições comuns: água, almoço, café e ônibus.
- `getFile` passa a usar timeout ampliado e uma retentativa para falhas transitórias.
- Download de áudio passa a usar duas tentativas e timeout de 75 segundos, com mensagens específicas para falhas de rede e divergências de etapa.
- `_process_voice` informa se a falha ocorreu ao solicitar os metadados, baixar, decodificar/transcrever ou enviar a resposta; não cria ação pendente em caso de falha.
- Adicionados testes de regressão dos exemplos "Agua 7 credito alimentacao" e "Lanche 8,00 nubank credito", da prévia real do Telegram e dos timeouts.
- Nenhuma alteração no banco de dados.
- 101 testes automatizados aprovados.

## 1.4.5 — decodificação robusta de áudio

- Mensagens de voz do Telegram (.oga/.ogg/Opus) e gravações do navegador são decodificadas via PyAV e normalizadas para WAV PCM mono/16 kHz antes do Whisper.
- `instalar_audio.bat` instala e valida explicitamente faster-whisper, CTranslate2 e PyAV, exibindo as bibliotecas FFmpeg empacotadas.
- VAD desativado para preservar fala curta de mensagens financeiras de 2–5 segundos e reduzir dependências no caminho crítico.
- Status de áudio passa a mostrar separadamente a disponibilidade do decodificador PyAV, versões e bibliotecas FFmpeg.
- Erros de decode e de transcrição incluem causa técnica resumida no chat e traceback completo no log, sem gerar lançamento.
- Ampliada a lista de extensões reconhecidas no download para `.opus` e `.mp4`, além de `.oga`, `.ogg`, `.mp3`, `.m4a`, `.wav` e `.webm`.
- Nenhuma alteração no banco de dados.
- 94 testes automatizados aprovados.


## 1.4.4 — padrões e arquivo de contas

- Corrigido o preenchimento da conta padrão em novos lançamentos e recorrências; o primeiro banco/conta ativa passa a ser padrão quando ainda não há uma preferência válida.
- A migração corrige perfis antigos sem conta padrão e remove marcações duplicadas de padrão.
- Débito passa a ser a preferência inicial de pagamento quando ainda não existe uma escolha válida; cada perfil mantém uma única forma de pagamento padrão.
- A listagem de formas de pagamento diferencia formas disponíveis da única forma efetivamente configurada como padrão.
- Configurações reorganizadas com instruções mais claras e status da preferência selecionada.
- Nova seção Contas arquivadas, com restauração e exclusão permanente quando a conta não possui histórico vinculado.
- A exclusão permanente é bloqueada quando há lançamentos, transferências, recorrências ou pagamentos de crédito relacionados.
- Adicionadas rotas de restauração e exclusão permanente, contagem de registros relacionados e testes de regressão.
- 90 testes automatizados aprovados.

## 1.4.3 — correções de recorrências e preferências

- Corrigido o erro `Cannot read properties of null (reading 'closest')` ao salvar recorrências: o formulário agora é capturado antes das operações assíncronas.
- Corrigido o salvamento da forma de pagamento em recorrências, incluindo seu identificador; a geração das parcelas recorrentes preserva o meio selecionado.
- Adicionado cadastro de categorias por perfil, com arquivamento e reativação sem apagar o histórico de lançamentos.
- Categorias cadastradas ficam disponíveis em lançamentos, recorrências e limites mensais.
- Adicionada preferência de forma de pagamento padrão, ao lado da conta padrão.
- Novos lançamentos e novas recorrências já abrem com banco e forma de pagamento padrão selecionados.
- Corrigidas outras rotinas assíncronas de formulários que poderiam usar `event.currentTarget` depois do envio.
- Preferência de pagamento padrão aplicada também às interpretações sem forma de pagamento explícita no assistente web e no Telegram.
- 84 testes automatizados aprovados.

## 1.4.2 — 2026-11-04

### Interpretação de lançamentos
- Ampliação das formas naturais de expressar despesas, receitas, depósitos e transferências.
- Reconhecimento de valores falados por extenso, valores compactos (`2k`, `2,5k`), contos/pilas e centavos falados.
- Suporte adicional a datas relativas e escritas por extenso, além de variações de parcelamento (`5x`, `5 vezes`, `cinco parcelas`).
- Limpeza de descrições com remoção de datas, horários, palavras de pagamento e referências de conta.
- Nova categoria **Esportes** e regras contextuais para compras de tênis, atividades esportivas, Vendas e reembolsos.
- Transferências como “mandei/enviei da conta A para conta B” só são inferidas quando as duas contas estão reconhecidas.
- Corrigida colisão entre valores como `R$ 99` e o aplicativo 99; o número não classifica por si só como Transporte.

### Áudio e transcrição
- Modelo padrão alterado para `medium`, com contexto de português brasileiro e vocabulário financeiro.
- Cache do modelo Whisper carregado para evitar recarregar a rede neural a cada áudio.
- Instalador usa o interpretador exato da `.venv` usada pelo serviço e valida `faster-whisper` e `ctranslate2`.
- Novo diagnóstico autenticado em `/assistant/audio/status`, com caminho do Python, versões e erro de importação.
- Telegram diferencia biblioteca ausente de falha de DLL, dependência interna, download do modelo ou decodificação do áudio.

### Compatibilidade
- Sem alteração de schema e sem migração de banco.
- 75 testes automatizados aprovados nesta release.

## 1.4.1 — 2026-11-04

### Aparência e personalização
- Configurações por perfil para fonte (Inter, Manrope, Space Grotesk ou fonte do sistema).
- Escala geral da interface de 90%, 100%, 110% ou 120%.
- Densidade confortável ou compacta, persistida no banco privado de cada usuário.
- Prévia da tipografia antes de salvar as preferências.

### Visão geral
- Dois indicadores dedicados no dashboard: **A receber de pessoas** e **A pagar a pessoas**.
- Valores calculados a partir dos compromissos pendentes, já descontando quitações parciais.
- Compromissos entre pessoas não são somados ao saldo bancário nem ao patrimônio líquido.

### Economias e investimentos
- Nova área baseada nas contas existentes dos tipos Poupança e Investimento.
- Totalizadores separados de economias, investimentos e total combinado.
- Ações de aplicar/guardar e resgatar/retirar por transferência entre contas.
- Exibição das metas existentes para acompanhar objetivos.
- Nenhuma tabela financeira duplicada: saldos vêm do razão das contas.

### Compatibilidade e testes
- Nenhuma migração destrutiva ou alteração necessária nas tabelas de movimentações.
- 63 testes automatizados aprovados na suíte desta release.

## 1.4.9 — Transporte Telegram resiliente
- Substituído `urllib` por `httpx.Client` persistente com pool de conexões.
- Timeouts divididos em connect/read/write/pool.
- Retry com backoff para chamadas idempotentes e downloads de mídia.
- Download de voz em streaming sem desligar keep-alive.
- Diagnóstico expõe método, duração, tentativas e última falha sem revelar o token.
- Arquivos incompletos/truncados são descartados e baixados novamente; nenhum áudio parcial chega ao Whisper.
