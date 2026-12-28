# Luca 1.9.0 (inclui 1.8.0 a 1.8.7) — agenda financeira, alertas e revisão completa

Não há migração de banco. Tudo o que é novo é calculado a partir dos dados que você já tem.

## O que você vai ver

**Visão geral**

- **Pontos de atenção** logo abaixo dos cards: conta negativa, limite perto de estourar, fatura vencendo, fatura atrasada, acerto atrasado e recorrência parada. Clique no aviso para ir à tela certa.
- **Próximos 30 dias:** tudo o que vai entrar ou sair, por data.
- **Saldo previsto no fim do mês:** quanto você deve ter no dia 30/31, considerando recorrências, lançamentos agendados e faturas. É uma estimativa; acertos com pessoas não entram na conta.

**Ao registrar uma despesa** em uma categoria com limite, o Luca avisa quando você passa de 80% e quando ultrapassa o limite.

**Telegram:** envie `/agenda` para receber os vencimentos, a previsão e os alertas. Frases como "mandei 100 pra Revolut da Caixa" e "guardei 200 na Reserva" agora são entendidas corretamente.

**No celular:** abra o Luca no navegador e use "Adicionar à tela inicial" para ter um ícone como de aplicativo. O endereço precisa ser o mesmo que você já usa para acessar o painel.

## Atualização no Windows

1. Feche o Luca e o serviço do Telegram, se estiverem abertos.
2. Faça uma cópia de segurança da pasta `data/` e do arquivo `.env`.
3. Extraia o ZIP 1.9.0 em uma pasta nova.
4. Copie a pasta `data/` e o `.env` da instalação anterior para a nova pasta.
5. Não copie `.venv`, `__pycache__` ou `.pytest_cache`.
6. Execute `iniciar.bat`.

## Como conferir

1. Abra a **Visão geral** e veja o bloco **Próximos 30 dias** com o saldo previsto.
2. Se alguma conta estiver negativa ou algum limite passar de 80%, o aviso aparece acima da agenda.
3. Registre uma despesa numa categoria com limite e veja o aviso na confirmação.
4. No Telegram, envie `/agenda`.

## Novidades da 1.8.1

Revisão de layout em todas as telas e janelas: campos alinhados na janela **Pagar fatura do cartão**, menu lateral acessível em notebooks e celulares com tela baixa, coluna de valor visível em **Próximas faturas** no celular e correções de elementos que saíam da tela em Configurações, Categorias e na Visão geral.

## Novidades da 1.8.2

Em **Minhas contas → Cartões de crédito**, o primeiro card agora diz se a fatura está **fechada** (aguardando pagamento) ou **aberta** (recebendo compras). Assim que você registra o pagamento da fatura fechada, o card passa a mostrar a fatura aberta, mesmo antes do dia do vencimento.

## Novidades da 1.8.3

**Comparar CSV com o Nubank:** em **Minhas contas → Ver fatura**, escolha o mês, envie o CSV da fatura exportado pelo app do Nubank e clique em **Comparar CSV**. O Luca agora reconhece compras com o mesmo valor mesmo quando o nome ou a data são diferentes, parcelas lançadas pelo banco no início do ciclo, recorrências já cobradas e lançamentos que são a soma de várias compras. O quadro **"Por que o Nubank está acima/abaixo do Luca"** mostra cada item que explica a diferença; o ideal é ver "✓ Diferença totalmente explicada".

**Dia do fechamento:** compras feitas no dia do fechamento agora entram só na fatura seguinte (antes apareciam nas duas). Confira em **Minhas contas → Editar** se o dia de fechamento e o de vencimento são os mesmos que o app do banco mostra.

**Se você criou lançamentos de "acerto"** para compensar compras do dia do fechamento que apareciam em duas faturas, eles não são mais necessários: use o comparador para encontrá-los ("Só no Luca") e exclua.

## Novidades da 1.8.4

No resultado de **Comparar CSV**, compras que o banco cobrou nesta fatura, mas que estão no Luca com data da fatura anterior, têm o botão **"Mudar para dd/mm"**. Lançamentos que existem só no Luca têm o botão **"Excluir"**. A comparação é refeita automaticamente após cada correção.

## Novidades da 1.8.5

Em **Comparar CSV**, o quadro **Sugestões de agrupamento** mostra lançamentos seus que parecem ser a soma de várias compras do banco (por exemplo, tudo o que você consumiu num rolê). Desmarque o que não fez parte e clique em **Confirmar**. Para agrupar sem sugestão, marque "agrupar" nas linhas "Só no Nubank" e escolha o lançamento no quadro **Agrupar compras do banco em um lançamento seu**. O Luca lembra dos agrupamentos nas próximas comparações. A tabela nova é criada sozinha na primeira execução.

No **Ver fatura**, os botões **‹ Anterior** e **Próxima ›** ao lado do mês trocam de fatura com um clique.

## Novidades da 1.8.6

Em **Minhas contas → Editar → Preferências**, escolha a **forma de pagamento padrão desta conta**. Ao selecionar a conta em um lançamento ou recorrência novos, essa forma é preenchida sozinha. O Telegram também passa a usá-la quando a mensagem não diz como foi pago.

## Novidades da 1.8.7

**Importar do CSV:** depois de comparar, use **Selecionar todas que faltam no Luca** e **Cadastrar selecionadas no Luca**. As categorias são sugeridas e podem ser editadas depois.

**Compra cancelada (ex.: Airbnb em 6x):** em Lançamentos, clique em excluir em qualquer parcela e escolha **Cancelar parcelas a partir de** a data em que cancelou. As parcelas já cobradas ficam. Quando o banco devolver o valor, registre o estorno como receita no Crédito, ou use o comparador de CSV, que mostra o estorno como "Só no Nubank" com o botão "Cadastrar".

## Novidades da 1.9.0

Não há migração de banco: a atualização é igual às anteriores.

**Lançamentos**
- Marque a caixinha de vários lançamentos (ou a do cabeçalho, para a página toda). Aparece uma barra para **mudar a categoria**, **mudar a data** ou **excluir** todos de uma vez. Em compras parceladas, só as parcelas marcadas mudam.
- Acima da lista ficam os **totais do filtro**: entradas, saídas e resultado de tudo o que o filtro encontrou.
- Ao cadastrar algo com o mesmo valor, na mesma conta e em data próxima de outro lançamento, o Luca pergunta se não é duplicado.
- Digite valores do jeito brasileiro: `1.234,56` ou `12,50`.
- Atalhos: `N` abre um novo lançamento e `/` leva à busca.

**Cartão**
- Em **Minhas contas → Editar → Cartão**, informe o **limite**. O card mostra quanto está disponível, contando as parcelas futuras como o banco faz. A partir de 80% aparece um aviso na Visão geral.
- **Ver fatura** mostra o status (Aberta, Fechada, Vencida ou Paga), quanto já foi pago ou abatido e quanto falta pagar, pela mesma regra do card da conta.
- Na fatura aberta, "Já no banco" é o número para comparar com o app do banco hoje; "Ainda não cobrado" são as recorrências previstas e as compras com data futura.

**Visão geral:** o saldo previsto do fim do mês agora desconta fatura vencida e não paga.
