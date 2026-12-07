# Hospedar o Luca em um servidor

O Luca pode ficar em uma VPS ou máquina virtual na nuvem. Nesse cenário, o painel e o bot continuam funcionando mesmo quando o computador pessoal está desligado. O servidor executa a aplicação; os usuários acessam o painel pelo navegador e continuam usando o bot do Telegram.

## Arquitetura inicial recomendada

Para a quantidade pequena de usuários de uma instalação pessoal ou compartilhada com amigos, comece com **uma única VPS**:

- Linux atualizado, com Python 3.11 ou superior.
- Uma única instância do Luca e um único processo de bot Telegram.
- FastAPI/Uvicorn ouvindo somente em `127.0.0.1:8000`.
- Caddy ou Nginx na frente, terminando HTTPS e encaminhando para o Luca.
- Um volume SSD persistente montado na pasta `data/`.
- Backup automático e externo da pasta de dados.

O Luca usa long polling no Telegram. Portanto, nesse primeiro desenho, o servidor só precisa fazer conexões de saída para a Bot API; não é necessário configurar webhook nem abrir uma porta de entrada para o Telegram. Para o painel, exponha apenas HTTPS pelo proxy reverso. Long polling e webhook são alternativas mutuamente exclusivas na Bot API.

## Onde ficam os dados

Preserve a pasta `data/` inteira no volume persistente. Ela contém:

- `luca-users.db`: usuários, sessões, convites, vínculos Telegram e fila persistente de atualizações.
- `users/<id>.db`: banco financeiro isolado de cada perfil.
- Arquivos de backup que você decidir manter.

Não use disco temporário/efêmero para essa pasta. Se o provedor recriar a máquina, o volume persistente precisa continuar associado ou ser restaurado a partir do backup. O `LUCA_CONTROL_DATABASE_PATH` pode apontar para `data/luca-users.db`; os bancos dos perfis são criados na pasta `users/` ao lado dele.

## SQLite ou PostgreSQL?

Para começar, SQLite pode funcionar bem se a aplicação e os arquivos de banco ficarem no mesmo servidor, em disco local persistente, com uma única instância do Luca. O projeto já separa os bancos por perfil, o que reduz a quantidade de conexões concorrentes sobre cada arquivo.

Não coloque os arquivos SQLite em NFS, SMB, Google Drive, OneDrive ou outro diretório sincronizado/rede. O modo WAL exige que os processos que usam o banco estejam na mesma máquina; sistemas de arquivos de rede podem não oferecer os bloqueios necessários.

Quando houver muitos usuários gravando ao mesmo tempo, mais de uma instância da aplicação ou necessidade de escalar horizontalmente, planeje uma migração para PostgreSQL. Isso exige adaptar a camada de persistência; não basta trocar uma variável de ambiente.

Referências: [quando usar SQLite](https://www.sqlite.org/whentouse.html), [WAL e limitações](https://www.sqlite.org/wal.html) e [SQLite sobre rede](https://www.sqlite.org/useovernet.html).

## Configurações e segurança

No `.env` do servidor:

```dotenv
LUCA_COOKIE_SECURE=1
TELEGRAM_BOT_TOKEN=seu_token_guardado_com_seguranca
TELEGRAM_RECOVERED_TEXT_MODE=mixed
TELEGRAM_OFFLINE_THRESHOLD_SECONDS=120
```

Não coloque o `.env` no GitHub nem dentro da imagem Docker. Use as variáveis de ambiente ou um gerenciador de segredos do provedor. Não publique a porta 8000 diretamente; o acesso ao painel deve passar por HTTPS. Restrinja SSH e firewall, mantenha o sistema atualizado e faça backup fora da própria VPS.

O banco SQLite atual não é criptografado pelo aplicativo. Proteja o disco e os backups com criptografia fornecida pelo sistema/provedor e acesso restrito. Não guarde senhas bancárias, códigos de autenticação nem números completos de cartões no Luca.

## Bot e recuperação de mensagens

Com o Luca ativo 24 horas na VPS, as mensagens chegam ao bot sem depender do computador de casa. A fila `telegram_inbox` continua importante: ela protege os updates depois que a aplicação os recebeu e persistiu. O Telegram, porém, mantém updates pendentes por no máximo 24 horas; se a própria VPS ficar indisponível por mais tempo, mensagens antigas podem deixar de estar disponíveis na Bot API.

## Roteiro de implantação

1. Criar a VPS e um usuário de sistema sem privilégios de administrador.
2. Instalar Python, dependências e o código de uma versão marcada/tagueada.
3. Montar um volume persistente e colocar a pasta `data/` nele.
4. Configurar o `.env` fora do repositório e ativar `LUCA_COOKIE_SECURE=1`.
5. Configurar serviço de inicialização automática (por exemplo, systemd) para manter uma única instância do Luca ativa.
6. Configurar domínio e proxy reverso com certificado HTTPS.
7. Testar login, isolamento entre perfis, bot, fila offline, backup e restauração.

A primeira implantação deve ser feita com cópia de teste do banco, nunca sobre a única cópia dos dados financeiros.
