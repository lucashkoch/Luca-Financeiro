# Atualização para Luca 1.4.7

## O que muda

A versão 1.4.7 adiciona um dicionário JSON de português brasileiro para o interpretador de mensagens. O dicionário cobre 28 categorias, aliases de intenções e formas de pagamento. O seletor de categorias recebe novas opções padrão quando o perfil é inicializado.

## Atualizar sem perder dados

1. Encerre o Luca e a tarefa automática antiga, se estiver ativa.
2. Faça backup de toda a pasta `data/` e do arquivo `.env`.
3. Extraia a versão 1.4.7 em uma pasta nova; não extraia por cima da instalação anterior.
4. Copie o `.env` antigo para a pasta nova.
5. Copie toda a pasta `data/` antiga para a pasta nova, mantendo `luca-users.db`, `users/`, backups e demais arquivos existentes.
6. Execute `iniciar.bat` na pasta nova.

## Banco de dados

Não há alteração destrutiva nem nova tabela. Na inicialização, `init_db()` inclui as categorias padrão faltantes com `INSERT OR IGNORE`; categorias personalizadas e lançamentos anteriores são preservados.

## Onde fica o dicionário

- Arquivo de dados: `app/financial_language_pt_br.json`
- Documentação: `docs/dicionario-de-linguagem.md`
- Regras de interpretação: `app/assistant.py`

O JSON pode ser ampliado em atualizações futuras. Ao adicionar uma expressão, inclua um teste que prove o reconhecimento e, quando houver ambiguidade, um teste para o sentido alternativo.

## Validação

A versão foi validada com 107 testes automatizados. A classificação continua sendo uma sugestão: revise a prévia do lançamento antes de confirmar.
