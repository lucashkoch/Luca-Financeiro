# Atualização para o Luca 1.4.6

Esta versão corrige a interpretação de mensagens curtas no Telegram e melhora o diagnóstico/retentativa de falhas de rede ao receber áudios. **Não há migração de banco de dados.**

## Atualizar sem perder dados

1. Feche o Luca pela janela do terminal (`Ctrl+C`) ou interrompa o serviço.
2. Faça uma cópia de segurança da pasta `data/` e do arquivo `.env`.
3. Extraia `luca-assistente-financeiro-v1.4.6.zip` em uma pasta nova.
4. Copie o `.env` antigo para a pasta nova. Não compartilhe nem publique esse arquivo: ele contém o token do Telegram e outras configurações privadas.
5. Copie a pasta `data/` antiga para a pasta nova, preservando os bancos por perfil.
6. Execute `iniciar.bat` na pasta nova.
7. Confira o status do Telegram em Configurações → Luca no Telegram e faça primeiro um teste de texto, sem confirmar um lançamento real.
8. Teste estas mensagens e confira os campos antes de confirmar:
   - `Agua 7 credito alimentacao` → descrição Água, categoria Alimentação, pagamento Crédito.
   - `Lanche 8,00 nubank credito` → descrição Lanche, conta Nubank, pagamento Crédito.
9. Para áudio, confira `http://127.0.0.1:8000/assistant/audio/status` no computador do Luca e envie uma nota curta. Se falhar, a resposta agora identifica a etapa (getFile, download, decodificação/transcrição ou envio).

## Observações

- O primeiro uso do Whisper pode baixar o modelo e levar mais tempo.
- Esta versão tenta novamente uma vez em caso de timeout transitório na obtenção/download do arquivo. Ela não consegue corrigir uma conexão de internet persistentemente indisponível.
- Em caso de falha, consulte `logs/luca-service.log` na pasta da instalação ativa. O log contém a exceção técnica; não envie o arquivo `.env` nem tokens.
- Nenhum lançamento é salvo automaticamente a partir de uma mensagem de voz: a transcrição e a prévia financeira continuam exigindo conferência e confirmação.
