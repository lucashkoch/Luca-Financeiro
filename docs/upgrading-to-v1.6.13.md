# Atualização do Luca — versão 1.6.13

Esta versão melhora o controle de cartão, compras parceladas e lançamentos recorrentes.

## O que mudou

- **Parcelamentos com parcelas restantes:** ao criar ou editar uma compra, informe o total original de parcelas, o número real da próxima parcela e quantas parcelas ainda faltam. O Luca cria apenas as parcelas futuras, mantendo a sequência do banco. Exemplo: próxima parcela `5/12`, com `8` restantes.
- **Duas formas de informar o valor:** escolha entre o valor de cada parcela ou o valor total original da compra. Quando você informa o total, o Luca divide pelo número original de parcelas, não pelo número restante.
- **Edição sem recriar parcelas pagas:** ao editar um grupo, o Luca reconstrói somente o cronograma não pago já cadastrado.
- **Recorrências automáticas:** o serviço verifica lançamentos vencidos na inicialização e a cada minuto enquanto está em execução. Se ficou desligado, recupera as datas que venceram. Um registro único por regra e data impede duplicação quando a geração automática e o botão manual coincidem.
- **Saldo inicial de fatura:** o lançamento pode ser marcado como saldo inicial de fatura. Ele continua compondo a dívida do crédito, mas não entra como uma nova compra nas despesas por categoria, relatórios e limites.
- **Ciclo de cartão vinculado à conta bancária:** contas comuns podem receber dia de fechamento e vencimento (por exemplo, Nubank fecha no dia 17 e vence no dia 24). A tela de fatura usa esse ciclo e considera o dia de fechamento anterior como início do intervalo, para acompanhar a apresentação do Nubank (por exemplo, 17/10 a 17/11).
- **Prévia de conciliação do CSV:** na tela da fatura, envie um CSV do Nubank com as colunas `date`, `title` e `amount`. O Luca compara data e valor, apresenta correspondências e divergências e oferece atalhos para conferir ou cadastrar. A prévia é somente leitura: não altera lançamentos sozinha.

## Atualizar

1. Feche o Luca.
2. Faça uma cópia de segurança da pasta `data/` e do arquivo `.env`.
3. Extraia a versão 1.6.13 em uma pasta nova.
4. Copie o `.env` e a pasta `data/` da instalação anterior para a nova pasta. Não copie `.venv/`.
5. Execute `iniciar.bat`. Na inicialização, o Luca aplica as migrações do banco automaticamente.
6. Em **Minhas contas**, abra **Fatura** na conta Nubank e informe fechamento `17` e vencimento `24`. Depois, use **Ver fatura** para consultar o ciclo e comparar o CSV.

Mantenha a instalação e o backup antigos até conferir o login, as contas, os lançamentos, as recorrências e as faturas.

## Ajustar os parcelamentos do Nubank já cadastrados

A atualização não tenta adivinhar e reescrever grupos antigos. Um grupo que foi criado com `1/8` para representar oito parcelas restantes não informa, por si só, qual era a numeração original do contrato. Para evitar alterar dados pagos ou valores por suposição, abra uma parcela do grupo no histórico e corrija estes campos com os dados do banco:

- **Total original de parcelas**;
- **Parcelas restantes a cadastrar**;
- **Número da próxima parcela**;
- **Valor de cada parcela** ou **valor total da compra**;
- **Data da próxima parcela**, preservando a data futura já cadastrada quando ela estiver correta.

No CSV enviado junto com a atualização, as parcelas mais recentes listadas em 17/10/2026 são: Amazon Br R$ 104,97 `3/12`; Nexfit R$ 119,60 `7/12`; Pier Seguradora R$ 46,44 `3/12`; Amazon R$ 17,36 `4/6`; Airbnb R$ 225,00 `4/6`; e Cap Sócio Furacão R$ 124,16 `4/6`. Se essas forem as últimas parcelas já lançadas no banco e as próximas ainda estiverem pendentes, a sequência restante a programar é:

| Compra | Próxima | Restantes | Valor por parcela |
|---|---:|---:|---:|
| Amazon Br / Monitor 300hz | 4/12 | 9 | R$ 104,97 |
| Nexfit Brasil | 8/12 | 5 | R$ 119,60 |
| Pier Seguradora / Seguro celular | 4/12 | 9 | R$ 46,44 |
| Amazon | 5/6 | 2 | R$ 17,36 |
| Airbnb (R$ 225,00) | 5/6 | 2 | R$ 225,00 |
| Sócio Furacão | 5/6 | 2 | R$ 124,16 |

Use essa tabela como referência para editar os grupos, não como autorização para criar registros em duplicidade. Confira a fatura que está em aberto e a data de cada parcela antes de salvar. Os números refletem o CSV enviado, não uma consulta em tempo real à conta Nubank.

## Saldo inicial e outubro

O padrão antigo `Fatura atual`, quando estiver como despesa no crédito e na categoria `Dívidas e financiamentos`, será classificado pela migração como saldo inicial. O lançamento não é apagado nem tem seu valor alterado. A fatura de outubro de R$ 4.520,74, com vencimento em 26/10/2026, foi paga em 23/10/2026 conforme o CSV enviado; não cadastre esse valor novamente como dívida de novembro.

## Conferência e segurança

- O CSV deve estar em UTF-8 e conter `date`, `title` e `amount`.
- A comparação considera compras e estornos no intervalo de fechamento a fechamento configurado, incluindo as datas de fechamento nas extremidades. Pagamentos da fatura são ignorados porque não são novas compras. Como o CSV fornece a data, mas não o horário de processamento, uma compra registrada exatamente no dia de fechamento pode exigir conferência com a fatura visual do banco.
- Correspondências automáticas usam data e valor exatos. Quando há mais de um candidato indistinguível, o Luca mostra a situação como ambígua.
- Nada é importado ou excluído durante a prévia. Revise divergências e salve correções manualmente.
- A atualização não inclui o banco de dados pessoal dentro do pacote de código. Os dados existentes permanecem na pasta `data/` que você copiar da instalação anterior.

## Verificações desta entrega

- 179 testes automatizados aprovados.
- Sintaxe Python compilada e sintaxe JavaScript verificada.
