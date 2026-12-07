# Atualizar para o Luca 1.2.0

A versão 1.2.0 melhora a interpretação de receitas, depósitos, despesas e transferências. Não há alteração destrutiva no esquema do banco de dados.

## Preservar seus dados

1. Feche o Luca antigo e interrompa o servidor no terminal com `Ctrl+C`.
2. Faça um backup pelo painel antigo em **Configurações → Baixar backup completo**.
3. Extraia a nova versão em uma pasta nova.
4. Copie o arquivo `data/luca.db` da instalação antiga para a pasta `data/` da nova instalação. Se sua instalação antiga ainda usa `data/pierre.db`, copie esse arquivo com o mesmo nome para `data/`; o Luca mantém compatibilidade com o nome antigo.
5. Execute `iniciar.bat` na nova pasta.
6. No navegador, faça uma atualização forçada com `Ctrl+F5`.

Não copie o arquivo `.env` inteiro sem revisar. Se você configurou senha ou opções locais, compare o `.env` antigo com `.env.example` e transfira apenas as configurações que reconhece. Nunca publique `.env`, bancos de dados ou backups no GitHub.

## Exemplos para testar o assistente

- `Depositei 2400 cabal na conta mãe` → entrada de R$ 2.400 na conta correspondente.
- `Gastei 85 reais no mercado na conta da mãe` → despesa de R$ 85.
- `Transferi 500 da Nubank para a conta da mãe` → transferência entre as duas contas, sem receita/despesa.
- `Gastei R$ 180 no cartão pela Nubank` → o Luca pergunta se foi crédito ou débito/qual cartão, em vez de adivinhar.

Confira os dados na prévia e clique em confirmar. Nenhum registro é criado antes da confirmação.
