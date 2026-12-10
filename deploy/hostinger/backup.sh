#!/usr/bin/env bash
# Cópia de segurança consistente do banco (com o sistema ligado). Agende no cron (ver docs/BACKUP-E-RESTAURACAO.md).
# Uso: backup.sh [dias_para_manter]   (padrão: 30 cópias mais recentes)
set -euo pipefail
MANTER="${1:-30}"
cd /opt/sindnorte/app/backend
set -a; . ./.env; set +a
/opt/sindnorte/venv/bin/python -m scripts.backup --destino /opt/sindnorte/backups --manter "$MANTER"
