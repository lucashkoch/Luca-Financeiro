# Atualização para a versão 1.5.0

Esta versão adiciona edição de lançamentos recorrentes, corrige o fechamento acidental de formulários ao selecionar texto e inclui um resumo individual na área **Devendo / A receber**.

## Atualizar

1. Pare o Luca.
2. Faça backup da pasta `data/` e do arquivo `.env`.
3. Extraia a nova versão em uma pasta nova.
4. Copie o `.env` e a pasta `data/` da instalação anterior.
5. Não copie a pasta `.venv`; ela será recriada conforme necessário.
6. Execute `iniciar.bat` e confira seus dados.

## O que testar

- Abra qualquer formulário e selecione todo o conteúdo de um campo de texto ou data; o formulário deve continuar aberto.
- Na tela **Recorrências**, use o ícone de lápis para editar uma recorrência e salve as alterações.
- Em **Devendo / A receber**, selecione uma pessoa no resumo individual. Confira os valores e use **Imprimir / salvar PDF** para gerar um resumo compartilhável.

Não há migração de banco de dados nesta versão.

## Observação sobre compromissos recorrentes entre pessoas

O resumo individual reúne todos os registros existentes para a pessoa, incluindo valores quitados e pendentes. O livro de acertos ainda não possui uma agenda automática de cobranças recorrentes; compromissos que se repetem devem ser cadastrados como registros separados.
