# Atualizar para o Luca 1.2.1

A versão 1.2.1 melhora os formulários, o comportamento responsivo dos botões e a digitação de datas. **Não há alteração no esquema do banco de dados nem migração necessária.**

## Atualização segura

1. Feche o Luca com `Ctrl+C` no terminal.
2. Faça uma cópia de segurança de `data/luca.db` (ou do banco que sua instalação usa).
3. Extraia a nova versão em uma pasta separada.
4. Copie seu banco de dados para a pasta `data` da nova instalação, preservando o nome do arquivo utilizado anteriormente.
5. Inicie a nova versão com `iniciar.bat`.
6. Confira contas, saldos e lançamentos antes de apagar a instalação antiga.

## O que mudou

- Datas agora podem ser digitadas como `dd/mm/aaaa`; o campo aplica a máscara e valida dias, meses e anos.
- Datas de eventos financeiros e quitações sugerem a data de hoje.
- No formulário de acertos, vencimentos, lembretes e observações ficam recolhidos em uma área opcional. Ao abrir essa área, as datas sugerem hoje, mas continuam editáveis e podem ser apagadas.
- O botão Cancelar não recebe mais o estilo de tamanho do ícone de fechar.
- Os botões do rodapé dos modais se ajustam em telas pequenas, sem se sobrepor.

As datas são convertidas para o formato ISO antes de chegar à API. Os dados já salvos permanecem compatíveis.
