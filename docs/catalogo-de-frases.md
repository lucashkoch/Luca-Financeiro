# Catálogo de linguagem do Luca

Este catálogo descreve exemplos de linguagem natural reconhecidos pelo parser do Luca. As frases são exemplos, não comandos obrigatórios: o usuário pode variar a ordem, usar abreviações ou falar por áudio. O parser utiliza regras determinísticas e contexto de contas/categorias. O Ollama, quando habilitado, é auxiliar e não deve sobrepor valor, intenção ou conta extraídos pelo núcleo.

Toda operação que altera dados precisa de confirmação. O Luca deve perguntar quando faltar informação essencial ou quando mais de uma conta/registro corresponder.

## 1. Entradas, depósitos e receitas

Intenção: dinheiro que entrou em uma conta. Não exigir forma de pagamento.

- `Depositei R$ 2.400 na conta da mãe`
- `Coloquei 500 reais na Nubank`
- `Fiz um depósito de R$ 300 na Caixa`
- `Recebi R$ 4.500 de salário na Caixa`
- `Caiu meu pagamento de R$ 3.200 na Nubank`
- `Entrou R$ 120 de reembolso na conta da mãe`
- `Meu cliente me pagou R$ 800 na Caixa`
- `R$ 2.500 de entrada na Nubank em 26/10, motivo: Cabal`

O sistema extrai valor, data, conta e motivo. `Salário` só deve ser categoria quando a mensagem indicar salário/pagamento; palavras vagas como `depósito` não devem ser convertidas em salário.

## 2. Despesas e compras

Intenção: dinheiro utilizado ou compromisso de compra. Para despesas, a forma de pagamento deve ser inferida ou perguntada.

- `Gastei R$ 45,90 no almoço no débito pela Nubank`
- `Paguei R$ 120 de internet via Pix pela Caixa`
- `Comprei um tênis de R$ 350 no crédito pela Nubank`
- `Passei R$ 80 no débito na farmácia pela Caixa`
- `Gastei 250 reais na tatuagem`
- `Gastei R$ 100 na conta da mãe, motivo: sinal tatuagem`
- `Paguei R$ 89,90 de combustível no Pix pela Nubank`
- `Assinei um serviço de R$ 29,90 no cartão de crédito pela Caixa`
- `Foi R$ 60 de mercado ontem no débito pela Nubank`

Quando o método não for informado, o sistema pode usar a forma padrão somente se isso estiver configurado e for seguro. Não deve adivinhar Débito/Crédito/Pix se a mensagem indicar apenas `cartão` sem especificar o tipo.

## 3. Contexto para categoria

Exemplos contextuais:

| Termos e contexto | Categoria esperada |
|---|---|
| almoço, restaurante, lanche, café, mercado, supermercado | Alimentação |
| ônibus, Uber, combustível, estacionamento, pedágio | Transporte |
| tatuagem, piercing, salão, barbeiro, manicure | Cuidados pessoais |
| curso de tatuagem, faculdade, matrícula, material de estudo | Educação |
| consulta, exame, dentista, farmácia, remédio | Saúde |
| aluguel, condomínio, energia, água, internet | Moradia |
| cinema, show, festival, jogo, passeio | Lazer |
| hotel, passagem, hospedagem, viagem | Viagem |
| veterinário, ração, pet shop | Pets |
| salário, pagamento mensal, remuneração | Salário |
| juros, rendimento de aplicação | Investimentos (receita) |

A classificação depende do contexto. `Tatuagem` como serviço pessoal não é `Educação`; `curso de tatuagem` é Educação. `Hotel` pode ser Viagem, mas se a descrição indicar moradia/aluguel, o contexto deve prevalecer. Se a intenção não estiver clara, usar Outros ou perguntar.

## 4. Transferências entre contas

Intenção: mover dinheiro próprio entre duas contas. Não é receita nem despesa.

- `Transferi R$ 500 da Nubank para a Caixa`
- `Mandei 300 reais da Caixa para a conta da mãe`
- `Passei 200 da Nubank para a carteira`
- `Movimentei R$ 100 da poupança para a conta corrente`

A origem e o destino precisam ser diferentes e identificáveis. Se a mensagem mencionar apenas uma conta, perguntar pela outra.

## 5. Compras no crédito e pagamento da dívida

Lançar compra no crédito:

- `Comprei um monitor de R$ 1.500 em 5x no crédito pela Nubank`
- `Passei R$ 300 no crédito pela Caixa, motivo: mercado`

Pagar compras já registradas no crédito:

- `Paguei R$ 350 da fatura do crédito da Nubank pela Caixa`
- `Quite R$ 500 das compras no crédito da Caixa usando Nubank`

No segundo caso, `Nubank` é a conta que acompanha as compras e `Caixa` a conta de onde sai o dinheiro, conforme a ordem explícita da frase. O Luca precisa exibir as duas contas e o valor na prévia. A quitação reduz o valor pendente e a conta de pagamento; não cria despesa duplicada. Se as duas contas não puderem ser identificadas, perguntar.

Use `/credito` para consultar os valores de compras no crédito ainda não quitadas.

## 6. Formas de pagamento

Padrão inicial: Débito, Crédito e Pix.

- `Cadastre forma de pagamento Vale-refeição`
- `Crie a forma de pagamento Cartão benefício`
- `Desative forma de pagamento Vale-refeição`
- `Quais formas de pagamento tenho?`

Débito, Crédito e Pix são formas padrão e não podem ser desativadas. Formas personalizadas podem ser arquivadas; o histórico não deve ser alterado.

## 7. Contas

- `Cadastrar conta Nubank corrente com saldo inicial de R$ 500`
- `Criar uma poupança Caixa com saldo inicial de R$ 2.000`
- `Criar carteira dinheiro com R$ 150`
- `Definir Nubank como conta padrão`
- `Arquivar conta Caixa` (somente se saldo e dívida forem zero)
- `/contas` para consultar os saldos

Não arquivar contas com saldo ou dívida. Não confundir o nome de uma pessoa com uma conta; por exemplo, `paguei R$ 50 para minha mãe` não significa automaticamente a conta `Conta da mãe`.

## 8. Limites mensais

- `Criar limite mensal de R$ 600 para Alimentação`
- `Quero limitar Transporte a R$ 250 por mês`
- `Defina R$ 1.000 de limite para lazer em 12/2026`
- `Remover limite mensal de Alimentação`
- `/limites` para consultar o mês atual

O sistema deve extrair categoria, valor e período. Se período não for informado, usar o mês atual e mostrar isso na confirmação.

## 9. Metas de economia

- `Criar meta de R$ 5.000 para viagem`
- `Guardei R$ 150 na meta viagem`
- `Adicionei R$ 300 à meta reserva`
- `Retirei R$ 50 da meta viagem`
- `Arquivar meta viagem`
- `/metas` para consultar o progresso

Contribuições de meta são marcações de planejamento, não transferências bancárias. Para mover dinheiro entre contas, usar uma transferência separada.

## 10. Devendo / A receber

Compromissos a receber:

- `Rafael me deve R$ 80 do jantar`
- `Tenho R$ 120 para receber da Ana, vence em 10/11/2026`
- `João ficou de me devolver R$ 50 da pizza, me lembre em 08/11/2026`

Compromissos a pagar:

- `Devo R$ 50 para Rafael pela pizza`
- `Preciso pagar R$ 200 para Ana até 15/11/2026`
- `Anote que devo R$ 90 ao João pela viagem e me lembre em 12/11/2026`

Quitar parcialmente ou totalmente:

- `Rafael me pagou R$ 40`
- `Recebi R$ 80 de Rafael`
- `Paguei R$ 50 para Rafael`

Se a pessoa tiver mais de um compromisso aberto na mesma direção, o Luca deve perguntar qual compromisso está sendo quitado. Não escolher o mais antigo sem confirmar.

Consulta: `/devendo`.

## 11. Recorrências

- `Criar despesa recorrente de R$ 120 de internet na Caixa todo mês via Pix`
- `Cadastrar salário recorrente de R$ 4.500 na Nubank mensalmente`
- `Criar aluguel de R$ 1.800 na Caixa todo mês`
- `Desativar recorrência internet`
- `/recorrencias` para consultar

Recorrências são regras. A geração dos lançamentos vencidos exige ação explícita no painel ou suporte do bot; o Luca não deve lançar valores automaticamente sem uma regra/confirmação clara.

## 12. Consultas

- `/saldo` ou `Quanto tenho somando minhas contas?`
- `Quanto tenho na Nubank?`
- `Quanto gastei com alimentação este mês?`
- `Quanto gastei em 2026?`
- `Quais foram meus maiores gastos?`
- `Quanto tenho a receber e quanto preciso pagar?`
- `/lancamentos` para consultar IDs recentes
- `/lembretes` para ver lembretes de acertos

## 13. Corrigir ou excluir registros

- `/lancamentos` exibe IDs recentes.
- `Corrigir lançamento 123 descrição para Almoço`
- `Corrigir lançamento 123 categoria para Alimentação`
- `Excluir lançamento ID 123`
- `Excluir compromisso ID 123`

Operações destrutivas sempre exigem confirmação. Se a alteração for complexa, envolver parcelamento ou houver mais de uma correspondência, o Luca deve orientar a edição pelo painel.

## 14. Regras de segurança da interpretação

1. Nunca gravar antes de mostrar uma prévia e receber confirmação.
2. Não inventar valores, contas, categorias específicas, data ou forma de pagamento.
3. Diferenciar entrada, despesa, transferência e acerto com pessoa.
4. Transferências internas não entram como receita/despesa.
5. Pagamento de compras no crédito não duplica a despesa.
6. Se houver mais de uma conta ou compromisso que corresponda ao texto, perguntar.
7. Frases sem verbo/intenção (por exemplo, `R$ 80 no restaurante`) são ambíguas e precisam de esclarecimento.
8. Texto transcrito de áudio é tratado como entrada não confiável e segue as mesmas regras de confirmação.
9. O modelo local só pode auxiliar; a validação financeira determinística prevalece.

## 15. Variações naturais de lançamentos

O usuário não precisa manter uma ordem rígida. O Luca tenta localizar os elementos da movimentação mesmo quando aparecem em posições diferentes. Os exemplos abaixo representam variações que devem produzir dados equivalentes, desde que a conta citada exista no perfil.

### Despesas — verbos e ordem variados

- `Gastei R$ 120 hoje no futebol pela Nubank no Pix`
- `Hoje saiu 120 reais da Nubank para o futebol, no Pix`
- `No Pix, paguei cento e vinte reais de futebol pela Nubank`
- `Nubank, Pix, futebol: gastei 120 reais hoje`
- `Foi R$ 120 de futebol hoje na Nubank via Pix`
- `Passei 120 no débito na farmácia pela Caixa`
- `Usei R$ 80 em dinheiro no almoço`
- `A Nubank cobrou R$ 59,90 de assinatura`
- `Comprei 2 camisetas por 120 na Nubank`
- `Paguei R$ 120 de internet pela Inter via Pix`

### Receitas, depósitos e entradas

- `Recebi R$ 3.200 de salário na Nubank`
- `Caiu meu pagamento de 3200 na Caixa`
- `Entraram 450 reais de reembolso na Nubank`
- `Depositei dois mil e quinhentos reais na conta da mãe`
- `Coloquei 500 reais na poupança`
- `Ganhei R$ 300 vendendo um monitor`
- `Vendi meu celular por 2,5k na Nubank`
- `Recebi duzentos e cinquenta reais e cinquenta centavos de freelance na Inter`

O Luca não deve transformar depósitos sem contexto em salário. Uma venda deve ser distinguida de uma compra e o recebimento de reembolso não deve ser classificado como salário.

### Transferências entre contas

- `Transferi R$ 500 da Nubank para a Caixa`
- `Mandei 500 reais da Caixa pra Nubank`
- `Enviei R$ 300 da carteira para a conta da mãe`
- `Passei 200 da Nubank para a poupança`
- `Fiz um TED de R$ 900 da Caixa para Nubank`
- `Fiz um Pix de 150 da Nubank pra Caixa`

Para classificar como transferência interna, o Luca precisa reconhecer as duas contas. Uma frase como `Mandei R$ 50 para Rafael` não deve ser tratada automaticamente como transferência entre contas próprias.

### Valores — formatos reconhecidos

- `R$ 1.250,90`
- `1250,90 reais`
- `1250 reais`
- `cento e vinte reais`
- `duzentos e cinquenta reais e cinquenta centavos`
- `dois mil e quinhentos`
- `2k`, `2 mil`, `2,5k` ou `1mi`
- `120 conto` ou `120 pila`

Para evitar confusão com quantidades, em frases como `comprei 2 camisetas por 120`, o valor após `por` tem prioridade sobre a quantidade de itens. Se houver mais de um valor monetário na frase (por exemplo, compra e troco), revise a prévia antes de confirmar.

### Datas e horários

- `hoje`, `ontem`, `anteontem` e `amanhã`
- `na sexta`, `sexta passada`, `última terça` e `próxima quarta`
- `semana passada`, `próxima semana` e `mês passado`
- `dia 4`, `04/11`, `04/11/2026` e `4 de novembro de 2026`
- `hoje às 19h`, `ontem de manhã` e `terça à noite`

O lançamento é salvo com a data reconhecida. O horário falado não altera o saldo e é removido da descrição.

### Formas de pagamento

- PIX: `no Pix`, `via Pix`, `por Pix`, `pelo Pix`
- Débito: `no débito`, `cartão de débito`, `pelo débito`
- Crédito: `no crédito`, `cartão de crédito`, `em 5x no crédito`
- Dinheiro: `em dinheiro`, `no dinheiro`, `em espécie`
- Boleto: `no boleto`, `boleto bancário`

`Cartão` sem indicar crédito ou débito é ambíguo. O Luca deve pedir esclarecimento em vez de escolher um método ao acaso.

### Parcelamento

- `em 5x`
- `em 5 vezes`
- `em cinco parcelas`
- `parcelado em três vezes`

Para gravar uma compra parcelada, a forma de pagamento precisa ser Crédito. Se a frase não deixar isso claro, confirme o método antes de salvar.

## 16. Categorias reconhecidas por contexto

| Categoria sugerida | Exemplos de termos |
|---|---|
| Alimentação | almoço, jantar, café, restaurante, lanche, iFood, padaria, pizza |
| Mercado | supermercado, hortifruti, atacadão, mercearia, sacolão |
| Transporte | Uber, ônibus, metrô, combustível, gasolina, pedágio, táxi, 99 com contexto de corrida |
| Moradia | aluguel, condomínio, luz, água, gás, internet, IPTU |
| Saúde | farmácia, médico, consulta, exame, dentista, remédio, terapia |
| Cuidados pessoais | tatuagem, tattoo, piercing, salão, barbeiro, manicure, estética |
| Esportes | futebol, pelada, quadra, futsal, beach tennis, natação, academia, musculação, pilates |
| Lazer | cinema, show, festa, bar, festival, balada, passeio |
| Viagem | viagem, hotel, hospedagem, pousada, passagem aérea |
| Veículo | IPVA, licenciamento, oficina, mecânico, troca de óleo, pneus, seguro do carro |
| Pets | pet shop, veterinário, ração, banho e tosa |
| Assinaturas | Netflix, Spotify, Prime, iCloud, mensalidade de serviço |
| Educação | curso, faculdade, escola, matrícula, idioma, inglês, professor, workshop |
| Salário | salário, ordenado, folha de pagamento |
| Freelance | freela, serviço prestado, trabalho extra, projeto freelancer |
| Compras | roupa, tênis (calçado), monitor, celular, notebook, eletrônicos |
| Vendas | vendi meu celular, venda de produto, vendi um monitor |
| Reembolsos | reembolso, devolução de compra, estorno |
| Presentes e doações | presente, aniversário, doação, vaquinha, contribuição |
| Serviços | diarista, faxina, eletricista, encanador, conserto, assistência técnica |
| Impostos e taxas | imposto, multa, DARF, DAS MEI, IRPF, taxa de cartório |
| Investimentos | rendimento, dividendo, juros recebidos, resgate, CDB, Tesouro Direto |

A classificação é contextual, não uma promessa de entender toda expressão possível. `Tênis` sozinho tende a ser uma compra; `jogar tênis` é Esportes. `Aula de inglês` é Educação; `aula de musculação` é Esportes. Termos novos ou pouco claros podem permanecer em Outros e devem ser corrigidos na prévia.

## 17. Falar com o Luca por áudio

O áudio é transcrito localmente com faster-whisper. Para melhorar o reconhecimento em português brasileiro, a versão 1.4.2 usa o modelo `medium` por padrão, vocabulário financeiro no contexto do Whisper, detecção de trechos de fala e cache do modelo já carregado. O primeiro uso baixa o modelo e exige conexão com a internet. O modelo `medium` usa mais CPU e memória do que `small`.

Dicas para uma transcrição mais fiel:

- Diga o valor com clareza e, quando necessário, fale os centavos: `cento e vinte reais e cinquenta centavos`.
- Separe a descrição: `Gastei 120 reais no futebol, pela Nubank, no Pix`.
- Pronuncie o nome da instituição e a forma de pagamento com nitidez.
- Evite gravar com música ou conversa ao fundo.
- Confira o texto transcrito e a prévia do lançamento; nunca confirme se o valor, a conta ou a descrição estiverem incorretos.

O diagnóstico do ambiente fica em `/assistant/audio/status` quando você estiver autenticado no painel. Ele informa o caminho do Python que está executando o Luca e se faster-whisper/ctranslate2 conseguem ser importados. A mensagem de falha diferencia pacote ausente, dependência/DLL, carregamento do modelo e decodificação do áudio.


## Dicionário extensível

O vocabulário de intenções, pagamentos e categorias foi extraído para [`app/financial_language_pt_br.json`](../app/financial_language_pt_br.json). Consulte [`dicionario-de-linguagem.md`](dicionario-de-linguagem.md) para entender a estrutura, as prioridades e como incluir aliases com testes.
