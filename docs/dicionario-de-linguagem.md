# Dicionário de linguagem financeira do Luca (pt-BR)

## Objetivo

O arquivo `app/financial_language_pt_br.json` concentra o vocabulário usado pelo interpretador para reconhecer intenções, formas de pagamento e categorias. A intenção é permitir ampliar e revisar a linguagem do Luca sem precisar editar um bloco de palavras dentro de `assistant.py`.

## Conteúdo da versão 1.0.0

- **28 categorias** disponíveis no classificador, incluindo `Outros` como fallback.
- **889 expressões únicas** nas listas de categorias (frases e palavras-chave; algumas expressões aparecem em mais de uma categoria por terem significados contextuais diferentes).
- **63 aliases de intenção** para despesas, receitas e transferências.
- **42 aliases de pagamento** para débito, crédito, Pix, dinheiro, boleto e transferência.

## Categorias cobertas

| Categoria | Exemplos de vocabulário reconhecido |
|---|---|
| Alimentação | almoço, restaurante, lanche, delivery, marmita, café |
| Mercado | supermercado, mercearia, atacarejo, açougue, feira |
| Moradia | aluguel, condomínio, conta de água/luz, gás, internet residencial |
| Transporte | Uber, táxi, ônibus, metrô, trem, pedágio |
| Veículo | gasolina, combustível, oficina, pneus, IPVA, revisão |
| Saúde | farmácia, consulta médica, exame, dentista, fisioterapia |
| Cuidados pessoais | barbeiro, salão, manicure, tatuagem, skincare |
| Educação | curso, faculdade, escola, idioma, material escolar |
| Esportes | futebol, pelada, quadra, academia, natação, tênis jogado |
| Lazer | cinema, show, festival, teatro, museu, videogame |
| Viagem | hotel, passagem aérea, hospedagem, pousada, viagem |
| Pets | veterinário, ração, banho e tosa, pet shop |
| Assinaturas | streaming, Netflix, Spotify, iCloud, serviços digitais |
| Compras | roupas, calçados, celular, notebook, móveis, eletrônicos |
| Serviços | faxina, eletricista, encanador, conserto, assistência técnica |
| Impostos e taxas | imposto de renda, DARF, DAS, cartório, tributos |
| Tarifas e encargos | tarifa bancária, anuidade, IOF, juros, multa |
| Dívidas e financiamentos | empréstimo, consignado, prestação, amortização |
| Seguros | seguro de vida, residencial, viagem e automotivo |
| Investimentos | CDB, LCI, LCA, Tesouro Direto, renda fixa, aporte |
| Salário | folha, holerite, ordenado, décimo terceiro, PLR |
| Freelance | freela, trabalho extra, consultoria, serviço prestado |
| Vendas | venda de produto, item usado, marketplace |
| Reembolsos | reembolso, estorno, devolução, ressarcimento |
| Benefícios | vale recebido, auxílio, benefício trabalhista, bolsa de estudos |
| Rendimentos | dividendos, juros recebidos, proventos, rendimento de aplicação |
| Presentes e doações | presente, lembrança, doação, contribuição, vaquinha |
| Outros | fallback quando não há evidência suficiente |

A lista completa de aliases está no JSON. A tabela acima é apenas um resumo legível.

## Como o parser usa o dicionário

1. Normaliza caixa e acentuação.
2. Procura expressões completas; não procura uma palavra dentro de outra. Assim, `Inter` não deve corresponder dentro de `internet`.
3. Considera hífen e espaço como separadores equivalentes e reconhece plurais comuns (`camiseta`/`camisetas`, `empréstimo`/`empréstimos`).
4. Dá mais peso a frases específicas do que a palavras genéricas.
5. Aplica regras contextuais para colisões conhecidas. Exemplo: `jogar tênis` é Esportes; `comprar um tênis` é Compras. Um vale-refeição recebido é Benefícios; usado para pagar almoço fica em Alimentação.
6. Se não houver evidência suficiente, retorna `Outros` em vez de inventar uma categoria.

Os nomes de bancos e contas **não** ficam fixos nesse JSON. Eles são reconhecidos dinamicamente a partir das contas ativas do perfil do usuário. Isso evita manter uma lista desatualizada de bancos ou misturar contas de perfis diferentes.

## Como adicionar uma expressão

Edite `app/financial_language_pt_br.json`:

- `intents.expense`, `intents.income` e `intents.transfer`: verbos e construções de intenção.
- `payment_methods`: expressões equivalentes aos códigos internos suportados.
- `categories`: cada item possui `name`, `priority`, `phrases` e `keywords`.
- `normalization.description_accent_fixes`: correções ortográficas seguras aplicadas às descrições.

Prefira frases específicas em `phrases` e palavras de significado consistente em `keywords`. Evite termos isolados ambíguos como `cartão`, `bar`, `99`, `entrada`, `saída` ou `aplicação`. Se uma palavra muda de significado conforme a frase, resolva a colisão em uma regra contextual do parser e crie testes para os dois sentidos.

Depois de modificar o dicionário, rode a suíte:

```bash
python -m pytest -q
```

Inclua pelo menos um teste positivo e um teste de colisão/ambiguidade quando adicionar um termo novo.

## Referências públicas usadas para desenhar a taxonomia

O dicionário foi curado para o vocabulário brasileiro do Luca, usando estas referências públicas como orientação estrutural. Os termos não foram copiados de listas proprietárias de aplicativos:

- [Pluggy — Classificação de Transações](https://v2.docs.pluggy.ai/pt/docs/products/transaction-categorization): referência sobre categorias úteis para organizar transações e sobre a necessidade de permitir correções de classificação.
- [Open Finance — Transaction Categories](https://docs.open-finance.ai/docs/transaction-categories): referência de taxonomia organizada em categorias principais e subcategorias e com separação entre despesas e receitas.
- [Banco Central do Brasil — Exemplos de arranjos de pagamento](https://bcb.gov.br/meubc/faqs/p/exemplos-de-arranjos-de-pagamento): terminologia de cartões, Pix, TED, cheques e boletos.
- [Organizze — Aplicativos para controle financeiro](https://www.organizze.com.br/blog/gestao-financeira/aplicativo-para-controle-financeiro): contexto de funcionalidades comuns em apps brasileiros, como contas, cartões, categorização, orçamento e acompanhamento de despesas.

## Limitações conhecidas

- A classificação por palavras é uma sugestão determinística, não uma garantia semântica. Descrições muito curtas ou com dois motivos diferentes podem continuar ambíguas.
- O parser registra uma movimentação por mensagem. Frases contendo várias compras independentes devem ser divididas em mensagens separadas.
- O usuário sempre deve revisar a prévia antes de confirmar. O dicionário não substitui a confirmação financeira.
