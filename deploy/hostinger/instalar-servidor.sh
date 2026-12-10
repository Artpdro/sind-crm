#!/usr/bin/env bash
# Instalação inicial num VPS Ubuntu 22.04/24.04 da Hostinger. Execute como root, uma vez:
#   bash instalar-servidor.sh https://github.com/Artpdro/sind-crm.git feature/producao-hostinger sistema.seudominio.com.br
# Depois siga docs/IMPLANTACAO-HOSTINGER.md (preencher o .env, certificado HTTPS e criar o administrador).
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Execute como root."; exit 1; }
REPO="${1:?URL do repositório}"; BRANCH="${2:?branch}"; DOMINIO="${3:?domínio (ex.: sistema.seudominio.com.br)}"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git nginx certbot python3-certbot-nginx sqlite3 ufw curl
id sindnorte >/dev/null 2>&1 || useradd --system --create-home --home-dir /opt/sindnorte --shell /usr/sbin/nologin sindnorte
mkdir -p /opt/sindnorte/data /opt/sindnorte/backups
if [ ! -d /opt/sindnorte/app/.git ]; then sudo -u sindnorte git clone --branch "$BRANCH" "$REPO" /opt/sindnorte/app; fi
sudo -u sindnorte python3 -m venv /opt/sindnorte/venv
sudo -u sindnorte /opt/sindnorte/venv/bin/pip install -q --upgrade pip
sudo -u sindnorte /opt/sindnorte/venv/bin/pip install -q -r /opt/sindnorte/app/backend/requirements.txt
if [ ! -f /opt/sindnorte/app/backend/.env ]; then
  sudo -u sindnorte cp /opt/sindnorte/app/backend/.env.production.example /opt/sindnorte/app/backend/.env
  sed -i "s#sistema.seudominio.com.br#$DOMINIO#g" /opt/sindnorte/app/backend/.env
fi
chown -R sindnorte:sindnorte /opt/sindnorte; chmod 700 /opt/sindnorte/data /opt/sindnorte/backups; chmod 600 /opt/sindnorte/app/backend/.env
cp /opt/sindnorte/app/deploy/hostinger/sindnorte.service /etc/systemd/system/sindnorte.service
cp /opt/sindnorte/app/deploy/hostinger/sindnorte-proxy.conf /etc/nginx/snippets/sindnorte-proxy.conf
# Primeiro só HTTP (o certificado ainda não existe); ativar-https.sh troca pela configuração final depois do certificado.
cat > /etc/nginx/sites-available/sindnorte <<NGINX
server { listen 80; listen [::]:80; server_name $DOMINIO; location / { return 404; } }
NGINX
ln -sf /etc/nginx/sites-available/sindnorte /etc/nginx/sites-enabled/sindnorte; rm -f /etc/nginx/sites-enabled/default
# Backup diário às 03:10 e conferência semanal do banco
cat > /etc/cron.d/sindnorte <<CRON
SHELL=/bin/bash
10 3 * * * sindnorte /opt/sindnorte/app/deploy/hostinger/backup.sh 30 >> /opt/sindnorte/backups/backup.log 2>&1
CRON
ufw allow OpenSSH; ufw allow 'Nginx Full'; ufw --force enable
systemctl daemon-reload
nginx -t && systemctl reload nginx
echo
echo "Servidor preparado. Faltam (veja docs/IMPLANTACAO-HOSTINGER.md): 1) editar /opt/sindnorte/app/backend/.env"
echo "2) bash /opt/sindnorte/app/deploy/hostinger/ativar-https.sh $DOMINIO   3) systemctl enable --now sindnorte   4) criar o administrador."
