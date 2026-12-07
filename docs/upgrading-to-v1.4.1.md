# Atualização incremental para o Luca 1.4.1

Esta versão adiciona personalização da interface, dois indicadores de valores a receber/pagar no resumo e uma área de Economias & Investimentos. **Não instale por cima da pasta anterior.** A atualização não exige migração destrutiva e mantém o mesmo modelo de contas e lançamentos.

## Antes de atualizar

1. Pare o Luca com `Ctrl+C` ou finalize a tarefa `Luca Assistente Financeiro` no Agendador de Tarefas.
2. Faça uma cópia completa da pasta `data/`.
3. Faça uma cópia segura do `.env` (ele pode conter o token do Telegram).
4. Não coloque essas cópias no GitHub nem as compartilhe.

## Instalar em pasta nova

1. Extraia o ZIP 1.4.1 em uma pasta nova, por exemplo `C:\Luca-v1.4.1`.
2. Copie o `.env` da versão anterior para a nova pasta.
3. Copie toda a pasta `data/` para a nova instalação, preservando `luca-users.db`, a pasta `users/`, backups e quaisquer arquivos existentes.
4. Execute `iniciar.bat`.
5. Entre com sua conta habitual. Não faça novo cadastro se já existe um perfil.

## O que muda

### Aparência

Abra **Configurações → Aparência**. Escolha Inter, Manrope, Space Grotesk ou fonte do sistema; ajuste a escala de 90% a 120% e selecione densidade confortável ou compacta. As preferências ficam salvas no banco do perfil conectado. A fonte baixada do Google Fonts pode usar uma alternativa do sistema quando não houver internet.

### Resumo geral

A visão geral passa a mostrar **A receber de pessoas** e **A pagar a pessoas**. São valores pendentes líquidos de quitações parciais. Permanecem separados do saldo das contas, do resultado do mês e do patrimônio líquido.

### Economias & investimentos

A nova área utiliza as contas existentes com tipo **Poupança** e **Investimento**. Não crie outro cadastro para o mesmo dinheiro se já houver uma conta representando aquela reserva ou aplicação. A tela apresenta os saldos dessas contas e metas de economia existentes.

- **Nova economia** cria uma conta do tipo Poupança.
- **Novo investimento** cria uma conta do tipo Investimento.
- **Aplicar / guardar** registra uma transferência para a conta escolhida.
- **Resgatar / retirar** registra uma transferência saindo da conta escolhida.

Assim, o saldo é alterado pelo razão normal de contas e não é contado duas vezes no patrimônio. A versão não consulta cotações ou rentabilidade de mercado automaticamente; atualize os valores por lançamentos/transferências conforme necessário.

## Depois de atualizar

1. Confira suas contas e os saldos na página **Minhas contas**.
2. Compare os valores de **A receber** e **A pagar** com a área **Devendo / A receber**.
3. Confira o total de economias e investimentos. Ele deve corresponder à soma das contas dos tipos Poupança e Investimento.
4. Abra Configurações, escolha a tipografia e o tamanho desejados e salve.
5. Teste o Telegram e a inicialização automática. Se mudou de pasta, execute `instalar_inicio_automatico.bat` na nova instalação.
6. Mantenha a pasta anterior e o backup até validar tudo.

## Recuperação

Se houver qualquer divergência, pare o Luca e restaure a cópia completa de `data/` e o `.env`. Não apague a pasta antiga até confirmar a integridade dos saldos, lançamentos e vínculos de Telegram.
