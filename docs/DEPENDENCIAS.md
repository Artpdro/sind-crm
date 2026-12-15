# Dependências

## Servidor (Hostinger VPS — Ubuntu 22.04/24.04)
Instaladas por `deploy/hostinger/instalar-servidor.sh`: `python3` (3.12+), `python3-venv`, `python3-pip`, `git`, `nginx`, `certbot` + `python3-certbot-nginx`, `sqlite3`, `ufw`, `curl`.
**Não precisa** de Node.js, PostgreSQL, Docker nem de banco externo.

## Python (`backend/requirements.txt` — só o que vai para produção)
| Pacote | Para quê |
|---|---|
| fastapi, uvicorn[standard] | API e servidor |
| sqlalchemy | acesso ao banco (SQLite) |
| pydantic-settings, email-validator | configuração (`.env`) e validação |
| argon2-cffi | hash de senhas (Argon2id) |
| openpyxl, xlrd, defusedxml | importar planilhas .xlsx/.xls e **exportar Excel** (defusedxml protege contra XML malicioso) |
| reportlab, pillow | PDFs (relatórios, lista de empresas, resumo da empresa, **Relatório de Débitos**); o Pillow trata as imagens (logo e mapa) |
| python-multipart | upload de anexos e planilhas |

`backend/requirements-dev.txt` (só para desenvolver/testar, **não instalar no servidor**): pytest, httpx, pypdf, xlwt, bandit, pip-audit.

Versões testadas aqui: Python 3.13, FastAPI 0.165, SQLAlchemy 2.1, reportlab 5.1, openpyxl 3.1.5.

## Frontend (só para quem for recompilar as telas)
Node.js 20+; `cd frontend && npm ci && npm run build` (gera `frontend/dist`, que é versionado e servido pelo backend). React 18, React Router, Vite, TypeScript. O servidor **não** precisa de Node.

## Serviços externos usados em execução
| Serviço | Uso | Se cair |
|---|---|---|
| Asaas (`api.asaas.com`) | boletos e clientes | cobranças ficam como estavam; tela avisa |
| Receita (BrasilAPI/ReceitaWS/CNPJ.ws) | situação cadastral | consulta manual falha com aviso |
| Nominatim/OpenStreetMap | localização no mapa e mapa dos PDFs | empresa fica "sem localização"; PDF usa mapa esquemático |
