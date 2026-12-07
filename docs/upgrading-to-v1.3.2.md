# Atualização para Luca v1.3.2

Esta versão melhora a interpretação de descrições e categorias. Não altera o esquema do SQLite e não exige migração.

## Atualizar sem perder dados

1. Encerre o Luca v1.3.1 (ou pare a tarefa em segundo plano, se estiver instalada).
2. Faça uma cópia de segurança do arquivo `.env` e de `data/luca.db`.
3. Extraia a v1.3.2 em uma pasta nova.
4. Copie o `.env` da instalação anterior para a pasta nova, mantendo o token do Telegram e o ID autorizado apenas localmente.
5. Copie `data/luca.db` para a pasta `data` da instalação nova.
6. Inicie com `iniciar.bat` e confira se contas, lançamentos e saldos foram preservados.
7. Se usa inicialização automática, execute `instalar_inicio_automatico.bat` na nova pasta e remova a tarefa antiga caso ela ainda aponte para a instalação anterior.

## O que muda na interpretação

- “Depositei R$ 2.500 na conta da mãe em 26/10 motivo: Cabal” gera descrição `Cabal`.
- “Gastei R$ 1.000 na conta da mãe motivo: Tatuagem” gera descrição `Tatuagem` e categoria `Cuidados pessoais`.
- “Paguei R$ 300 por um curso de tatuagem” gera categoria `Educação`.
- Quando um nome próprio não dá contexto suficiente, o Luca mantém `Outros` em vez de inventar salário, investimento ou outra categoria.

A categoria `Cuidados pessoais` passa a aparecer nos novos lançamentos e seletores. Lançamentos antigos não são recategorizados automaticamente; edite-os no painel se quiser atualizar o histórico.
