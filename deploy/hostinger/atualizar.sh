#!/usr/bin/env bash
# Atualiza o sistema para a versão mais recente da branch publicada. Uso (como root): atualizar.sh [branch]
# Ordem segura: 1) backup  2) código novo  3) dependências  4) reinicia (a aplicação migra o banco sozinha, com backup extra)  5) confere.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Execute como root (sudo)."; exit 1; }
BRANCH="${1:-main}"
APP=/opt/sindnorte/app
sudo -u sindnorte /opt/sindnorte/app/deploy/hostinger/backup.sh 30
ANTES="$(sudo -u sindnorte git -C "$APP" rev-parse --short HEAD)"
sudo -u sindnorte git -C "$APP" fetch origin "$BRANCH"
sudo -u sindnorte git -C "$APP" checkout "$BRANCH"
sudo -u sindnorte git -C "$APP" merge --ff-only "origin/$BRANCH"
sudo -u sindnorte /opt/sindnorte/venv/bin/pip install -q -r "$APP/backend/requirements.txt"
systemctl restart sindnorte
sleep 4
if curl -fsS http://127.0.0.1:8000/api/health >/dev/null; then
  echo "Atualizado ($ANTES -> $(git -C "$APP" rev-parse --short HEAD)) e no ar."
else
  echo "FALHOU ao subir. Voltando para $ANTES..."
  sudo -u sindnorte git -C "$APP" reset --hard "$ANTES"
  systemctl restart sindnorte
  echo "Se o banco já tinha sido migrado, restaure o backup mais recente: deploy/hostinger/restaurar.sh <arquivo>"
  exit 1
fi
