# Atualizar para o Luca 1.3.1

A versão 1.3.1 adiciona tema escuro como padrão e alternância entre tema escuro e claro no cabeçalho. A preferência é salva no navegador (`localStorage`).

## Atualização sem perder dados

1. Encerre o Luca antes de copiar o banco. Se a inicialização automática estiver ativa, pare a tarefa no Agendador de Tarefas ou execute `remover_inicio_automatico.bat` na instalação antiga.
2. Faça backup da pasta `data` e do arquivo `.env`.
3. Extraia a versão 1.3.1 em uma nova pasta (ou atualize a pasta atual preservando seus dados).
4. Copie o `.env` existente para a pasta da nova versão.
5. Copie o banco SQLite de `data` para a pasta `data` da nova versão. Preserve `luca.db` ou o nome de banco que você já utiliza.
6. Execute `iniciar.bat` e confira o painel.
7. Se instalou em uma pasta diferente e utiliza inicialização automática, execute `instalar_inicio_automatico.bat` na pasta nova.

Não há alteração no esquema do banco de dados e nenhuma migração é necessária. O tema é independente do banco: na primeira abertura da versão 1.3.1, o tema escuro é aplicado. A escolha passa a ser lembrada naquele navegador e perfil do Windows.

## Alternar o tema

- Clique em **Tema claro** no cabeçalho para mudar para a paleta clara.
- Clique em **Tema escuro** para voltar à paleta escura.

O botão atualiza também as cores dos gráficos. A preferência não é sincronizada entre navegadores ou computadores.
