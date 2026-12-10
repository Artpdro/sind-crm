#!/usr/bin/env bash
# Emite o certificado Let's Encrypt e liga a configuração final do Nginx (HTTPS + redirecionamento). Como root:
#   ativar-https.sh sistema.seudominio.com.br e-mail-para-avisos@seudominio.com.br
# Pré-requisito: o DNS do domínio (registro A) já aponta para o IP do VPS.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Execute como root."; exit 1; }
DOMINIO="${1:?domínio}"; EMAIL="${2:?e-mail para avisos de renovação}"
certbot certonly --nginx -d "$DOMINIO" -m "$EMAIL" --agree-tos --no-eff-email -n
sed "s#sistema.seudominio.com.br#$DOMINIO#g" /opt/sindnorte/app/deploy/hostinger/nginx-sindnorte.conf > /etc/nginx/sites-available/sindnorte
nginx -t
systemctl reload nginx
echo "HTTPS ativo em https://$DOMINIO (renovação automática pelo certbot.timer)."
