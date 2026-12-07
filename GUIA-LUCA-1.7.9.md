# Luca 1.7.9 (inclui 1.7.8) — contas mais claras, transferências visíveis e revisão de textos

Esta versão corrige o saldo inicial que não salvava e fecha lacunas de uso. Não há migração de banco.

## O que mudou para você

- **Minhas contas → Editar:** formulário em três seções (Dados da conta, Cartão de crédito, Preferências). O saldo inicial é o da **conta** e passa a salvar. O botão **Lançamentos** abre a lista filtrada pela conta.
- **Lançamentos → painel "Transferências e pagamentos de fatura":** veja e exclua transferências e pagamentos de fatura registrados por engano. Os saldos são recalculados.
- **Pagar fatura do cartão** (antes "Quitar compras no crédito"): escolha a conta com as compras no crédito e a conta de onde saiu o dinheiro.
- **Exportar CSV:** em Lançamentos exporta a lista filtrada; em Relatórios exporta o mês selecionado.
- **Metas:** botão × para arquivar.
- Transferência que deixa a conta negativa grava normalmente e mostra um aviso para conferir o saldo inicial.

## Atualização

Mesmos passos das versões anteriores: feche o Luca, copie `data/` e `.env`, extraia o ZIP em pasta nova, copie `data/` e `.env` de volta e execute `iniciar.bat`. Depois de abrir, use Ctrl+F5 para o navegador carregar a tela nova.

## Novidades da 1.7.9

- O tipo da conta pode ser alterado em **Editar**.
- Arquivar conta agora é o ícone no canto superior direito do card.
- A opção de dividir lançamento entre categorias foi removida da lista de lançamentos.
