# Atualização para o Luca 1.4.4

Esta versão corrige o preenchimento dos padrões, melhora a área de configurações e adiciona a gestão de contas arquivadas.

## Atualizar sem perder seus dados

1. Encerre o Luca antes de atualizar.
2. Faça uma cópia de segurança da pasta `data/` e do arquivo `.env`.
3. Extraia `luca-assistente-financeiro-v1.4.4.zip` em uma pasta nova.
4. Copie o arquivo `.env` da instalação anterior para a nova pasta.
5. Copie a pasta `data/` da instalação anterior para a nova pasta, preservando todos os arquivos SQLite.
6. Execute `iniciar.bat` na nova pasta.

Na inicialização, o Luca executa as migrações aditivas automaticamente. Nenhum lançamento ou histórico é apagado.

## O que muda nos padrões

- Se o perfil já tinha uma conta padrão ativa, ela é preservada.
- Se o perfil tinha contas ativas mas nenhuma marcada como padrão, a conta ativa mais antiga que não seja cartão de crédito será selecionada.
- Se o perfil ainda não tinha uma forma de pagamento padrão válida, Débito será selecionado inicialmente.
- Cada perfil terá apenas uma forma de pagamento marcada como padrão. A preferência pode ser alterada em **Configurações → Padrões para novos lançamentos** ou diretamente na lista de formas de pagamento.
- Ao abrir um novo lançamento ou recorrência, a conta e a forma de pagamento escolhidas serão preenchidas automaticamente.

## Contas arquivadas

Abra **Minhas contas** e role até a seção **Contas arquivadas**.

- **Restaurar** reativa a conta e a torna disponível novamente nos lançamentos.
- **Excluir permanentemente** aparece habilitado apenas quando não há lançamentos, transferências, recorrências nem pagamentos de crédito associados.
- Contas com histórico vinculado podem ser restauradas, mas não são apagadas permanentemente. Isso protege os registros financeiros antigos e mantém a integridade do banco.

## Observação

A exclusão permanente não é um mecanismo para apagar o histórico financeiro. Para contas que já participaram de movimentações, mantenha-as arquivadas ou restaure-as quando precisar consultar o histórico.
