# Atualização para o Luca 1.6.16

- Não há migração de banco de dados nesta versão.
- A tela Lançamentos ganhou o botão **Duplicar**. A cópia abre como um novo lançamento, com data de hoje, sem alterar o original.
- Ao duplicar uma linha de compra parcelada, apenas o valor daquela parcela é copiado como lançamento simples; ajuste o formulário caso queira cadastrar uma nova compra parcelada.
- Saldos iniciais de fatura não podem ser duplicados.
- O `.env.example` não lista mais `LUCA_ACCESS_PASSWORD`, pois essa variável não era usada pelo aplicativo. O login por perfil permanece inalterado.

Antes de atualizar, faça backup da pasta `data/` e do `.env`. Extraia a versão nova em uma pasta separada, copie seus dados e configurações e inicie com `iniciar.bat`. Confira as movimentações antes de remover a instalação anterior.
