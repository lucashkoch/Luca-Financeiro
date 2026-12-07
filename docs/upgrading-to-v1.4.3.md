# Atualização Luca 1.4.3

## O que mudou

- Correção do erro ao salvar recorrências.
- A forma de pagamento escolhida passa a ser salva junto à regra recorrente e reaproveitada quando os lançamentos vencidos são gerados.
- Cadastro de categorias com arquivamento/reativação. Categorias arquivadas deixam de aparecer nos novos cadastros, mas o histórico permanece intacto.
- Preferência de banco/conta e forma de pagamento padrão para novos lançamentos e novas recorrências.

## Atualizar sem perder dados

1. Feche o Luca e confirme que o processo/terminal foi encerrado.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia esta versão em uma pasta nova (não extraia por cima da instalação anterior).
4. Copie o `.env` antigo para a nova pasta.
5. Copie a pasta `data/` da instalação anterior para a nova pasta.
6. Execute `iniciar.bat`.
7. Abra **Configurações → Padrões de lançamento** e selecione o banco e o tipo de pagamento desejados.
8. Abra **Categorias** para adicionar categorias próprias.
9. Crie uma recorrência de teste e confira se ela aparece na lista; não repita o cadastro se o registro já estiver listado.

As tabelas novas são criadas de forma incremental no banco de cada perfil. Não é necessário apagar ou recriar o banco. O arquivo `.env` e os bancos SQLite não devem ser enviados ao GitHub.

## Observação sobre recorrências antigas

Regras já existentes continuam válidas. Quando não possuírem um identificador de forma de pagamento, a regra manterá o código de pagamento que já estava salvo.
