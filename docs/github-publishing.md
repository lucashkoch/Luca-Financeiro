# Publicação no GitHub

1. Crie um repositório vazio chamado `luca-assistente-financeiro`.
2. Copie a pasta do projeto para o computador, sem `.env`, bancos ou backups.
3. Abra o terminal na raiz do projeto.
4. Execute:

```powershell
git init -b main
git add .
git status
git commit -m "feat: initial Luca release"
git remote add origin https://github.com/SEU-USUARIO/luca-assistente-financeiro.git
git push -u origin main
```

Antes de criar o commit, confirme que `git status` não lista `.env`, `data/luca.db`, `data/pierre.db`, backups, extratos ou arquivos de áudio privados. Se um segredo já foi enviado ao Git, removê-lo do último commit não invalida o segredo: revogue/rotacione a credencial e limpe o histórico conforme necessário.

O workflow em `.github/workflows/tests.yml` roda `pytest` em pushes e pull requests.
