# Publicação na Hostinger — passo a passo

## 0. O que a Hostinger suporta (leia primeiro)

A própria Hostinger informa que **Python só é suportado nos planos VPS**: os planos *Web* e *Cloud* não dão acesso root, necessário para instalar o Python e as bibliotecas ([Is Python supported at Hostinger?](https://www.hostinger.com/support/3648030-is-python-supported-at-hostinger/), [linguagens e frameworks suportados](https://www.hostinger.com/support/which-programming-languages-and-frameworks-are-supported-at-hostinger/)). O sistema é **FastAPI (Python)**, então:

| Plano Hostinger | Serve? | Observação |
|---|---|---|
| **VPS (KVM 1 ou maior)** | **Sim — recomendado** | Ubuntu 22.04/24.04. 1 vCPU / 4 GB já sobra para ~5 mil empresas. |
| Web / Cloud (hospedagem compartilhada) | **Não** | Sem Python/FastAPI. Não há como rodar o backend ali. |
| Hostinger Node.js (Web/Cloud) | Não | O backend não é Node. Reescrever seria outro projeto. |

Consequência: custo mensal de um VPS e responsabilidade por manter o servidor (atualizações do Ubuntu, backup). Este guia automatiza o que dá.

**Arquitetura final (tudo no mesmo VPS):**

```
Internet ──HTTPS──► Nginx (80/443, certificado Let's Encrypt, limite de login)
                      └──► uvicorn 127.0.0.1:8000  (FastAPI; também entrega as telas de frontend/dist)
                              └──► SQLite  /opt/sindnorte/data/sindnorte.db   (backup diário em /opt/sindnorte/backups)
```

- **Frontend:** já vem compilado em `frontend/dist` (commitado) e é servido pelo próprio backend. **Não precisa de Node no servidor.**
- **Banco:** SQLite (arquivo). É adequado ao porte (um escritório, poucos usuários simultâneos). Se um dia houver muitos usuários, o caminho é PostgreSQL (ver `docs/postgres-producao/`, plano antigo — o esquema dele está desatualizado).
- **Um único processo** (`--workers 1`): o SQLite e as rotinas automáticas (geocodificação, Receita, conferência do Asaas) rodam dentro dele.

## 1. Antes de começar

1. **Contrate o VPS** (Ubuntu 22.04 ou 24.04) e anote o **IP**.
2. **Domínio/subdomínio** (ex.: `sistema.seuescritorio.com.br`): crie um registro **A** apontando para o IP do VPS. Aguarde propagar (`ping sistema.seuescritorio.com.br` deve mostrar o IP).
3. **Seus dados atuais:** o arquivo `backend/data/sindnorte.db` da instalação em uso (a do Windows). Ele **não vai mais para o GitHub** (veja a seção 7).

## 2. Instalar o servidor (uma vez)

Conecte por SSH (`ssh root@IP`) e execute:

```bash
apt-get update && apt-get install -y git
git clone --branch feature/producao-hostinger https://github.com/Artpdro/sind-crm.git /tmp/sind
bash /tmp/sind/deploy/hostinger/instalar-servidor.sh https://github.com/Artpdro/sind-crm.git feature/producao-hostinger sistema.seuescritorio.com.br
```

O script instala Python, Nginx, certbot e sqlite3; cria o usuário de serviço `sindnorte` (sem login), as pastas `/opt/sindnorte/{app,data,backups}`, o ambiente virtual com as dependências, o serviço, o backup diário (03:10) e o firewall (só SSH e HTTP/HTTPS).

## 3. Configurar o `.env`

```bash
nano /opt/sindnorte/app/backend/.env
```

O arquivo já vem do modelo `backend/.env.production.example` com o domínio preenchido. Confira/preencha:

- `APP_ENV=production`, `COOKIE_SECURE=true`, `ALLOWED_ORIGINS=https://SEU-DOMINIO`, `TRUST_PROXY_HEADERS=true` — **já estão certos**; a aplicação se recusa a iniciar se `COOKIE_SECURE` ou `ALLOWED_ORIGINS` estiverem inseguros.
- `APP_SECRET_KEY` — **obrigatório**: gere com `openssl rand -hex 32`. Cifra as chaves do Asaas no banco. Guarde uma cópia **fora do servidor e separada dos backups** (sem ela as chaves guardadas não abrem; basta cadastrá-las de novo).
- `SINDICATO_INICIAL_NOME` — só vale ao migrar um banco que já tem empresas (elas vão para este sindicato; padrão `Sindinorte`).
- `ASAAS_*` — **não são mais necessárias**: cada sindicato tem a própria conta do Asaas, cadastrada pelo superadmin na tela **Sindicatos**. (Se você já tinha a chave no `.env`, veja a seção 6.)
- `GEOCODER_EMAIL` — um e-mail de contato seu (exigência do serviço de mapas).

O arquivo fica com permissão `600` (só o serviço lê). **Nunca** envie o `.env` ao GitHub (já está no `.gitignore`).

## 4. HTTPS e subir o sistema

```bash
bash /opt/sindnorte/app/deploy/hostinger/ativar-https.sh sistema.seuescritorio.com.br seu-email@seuescritorio.com.br
systemctl enable --now sindnorte
curl -s http://127.0.0.1:8000/api/health        # deve responder {"status":"ok"...}
```

O certificado Let's Encrypt renova sozinho (`systemctl list-timers | grep certbot`).

## 5. Criar o administrador

Sem senha fixa em lugar nenhum: o comando pergunta a senha no terminal (não aparece na tela nem no histórico).

```bash
cd /opt/sindnorte/app/backend
sudo -u sindnorte bash -c 'set -a; . ./.env; set +a; /opt/sindnorte/venv/bin/python -m scripts.admin create-superadmin SEU_USUARIO --email voce@escritorio.com.br'
```

O **superadmin** é o dono do sistema: vê todos os sindicatos. Depois de entrar em `https://sistema.seuescritorio.com.br`:

1. Tela **Sindicatos** → **Novo sindicato** (uma vez para cada sindicato atendido).
2. Tela **Usuários** → crie o **Administrador** de cada sindicato (escolhendo o sindicato) e os **Usuários Comuns**. Cada administrador só enxerga e gerencia o próprio sindicato.

Pelo terminal: `... scripts.admin create-user NOME --perfil admin|comum --sindicato SLUG`. Prompts prontos em `docs/PROMPTS-USUARIOS.md`.

## 6. Asaas em produção

**Uma conta do Asaas por sindicato**, tudo pela tela, sem mexer no servidor:

1. Superadmin → **Sindicatos** → *Asaas e opções* do sindicato → escolha **Teste**, cole a chave e **Salvar** (o sistema confere a chave no Asaas antes de guardar). A chave nunca mais aparece: só “termina em ••••XXXX”.
2. **Ativar aviso imediato de pagamento**: o sistema cadastra sozinho, no Asaas daquele sindicato, um endereço próprio (`https://sistema.seuescritorio.com.br/api/asaas/webhook/<código-da-conta>`) com um token gerado e guardado cifrado. Cada conta tem o seu; você não digita nada.
3. Superadmin escolhe o sindicato → **Asaas** → **Atualizar tudo agora**. Confira clientes e cobranças no Sandbox.
4. Só então volte em *Sindicatos* e troque o ambiente para **Valendo** com a chave de produção.

**Já tinha a chave no `.env`?** Rode uma vez, no servidor, `python -m scripts.migrar_asaas_env` (copia para o primeiro sindicato, cifrada) e depois apague `ASAAS_*` do `.env`.
4. O servidor precisa alcançar `api.asaas.com`/`api-sandbox.asaas.com` por HTTPS (saída liberada por padrão no VPS). Teste: `curl -sI https://api-sandbox.asaas.com/v3 | head -1`.
5. Mesmo sem webhook, a conferência automática (a cada 30 min) mantém os pagamentos atualizados.

## 7. Levar os dados atuais para o servidor (sem perder nada)

> **Mudança importante:** o arquivo do banco (`sindnorte.db`) estava **dentro do repositório público do GitHub**. Nesta branch ele deixou de ser versionado (continua intacto no seu computador). Dados de empresas e hashes de senha **não devem** ficar em repositório público.

1. No Windows, rode **BACKUP.bat** e pegue o arquivo gerado em `backend\backups\sindnorte-AAAAMMDD-HHMMSS.db` (ele tem todas as empresas, usuários, interações e anexos).
2. Envie ao servidor: `scp sindnorte-AAAAMMDD-HHMMSS.db root@IP:/root/`
3. No servidor: `bash /opt/sindnorte/app/deploy/hostinger/restaurar.sh /root/sindnorte-AAAAMMDD-HHMMSS.db`
4. Ao iniciar, o sistema **migra o banco sozinho** para a versão atual, fazendo antes uma cópia `pre-migracao-*.db` em `/opt/sindnorte/backups`. Os usuários antigos **Operador/Visualizador viram "Usuário Comum"** (somente consulta); os Administradores seguem iguais. Se algum operador precisar editar, a tela **Usuários** promove a Administrador.
5. Apague o `/root/sindnorte-*.db` do servidor depois (`shred -u`).

> Ensaio feito: a migração foi executada de ponta a ponta numa cópia do banco que estava no repositório (5.064 empresas, 2 usuários, 5 interações): tudo preservado, `integrity_check` ok, nenhuma violação de chave estrangeira.

## 8. Atualizar o sistema no futuro

```bash
sudo bash /opt/sindnorte/app/deploy/hostinger/atualizar.sh feature/producao-hostinger   # ou main, depois que você mesclar
```

Faz, nesta ordem: backup → código novo → dependências → reinício (o banco migra sozinho, com cópia extra) → verificação de saúde. Se não subir, volta o código anterior e avisa como restaurar o banco.

## 9. Manutenção e diagnóstico

| Tarefa | Comando |
|---|---|
| Ver se está no ar | `systemctl status sindnorte` |
| Logs da aplicação (erros, geocodificação, Asaas) | `journalctl -u sindnorte -n 100 --no-pager` (acompanhar: `-f`) |
| Reiniciar | `systemctl restart sindnorte` |
| Backup manual | `sudo -u sindnorte /opt/sindnorte/app/deploy/hostinger/backup.sh` |
| Espaço em disco | `df -h /opt/sindnorte` |
| Atualizações de segurança do Ubuntu | `apt-get update && apt-get -y upgrade` (mensal) e `reboot` se pedir |
| Redefinir senha de alguém | tela **Usuários → Redefinir senha** (ou `python -m scripts.admin reset-password USUARIO`) |

Os erros inesperados aparecem ao usuário só como mensagem genérica; o detalhe técnico vai para o `journalctl`, nunca para a tela.

## 10. Checklist de segurança do servidor

- [ ] Acesso SSH por **chave** (desative senha em `/etc/ssh/sshd_config`: `PasswordAuthentication no`).
- [ ] `ufw status` mostra só OpenSSH e Nginx Full.
- [ ] `ls -l /opt/sindnorte/app/backend/.env` → `-rw-------` e dono `sindnorte`.
- [ ] `https://SEU-DOMINIO` abre com cadeado; `http://` redireciona para `https://`.
- [ ] Backup copiado para **fora do VPS** (ver `docs/BACKUP-E-RESTAURACAO.md`) — o snapshot do painel da Hostinger também ajuda.
- [ ] Teste de restauração feito pelo menos uma vez.
