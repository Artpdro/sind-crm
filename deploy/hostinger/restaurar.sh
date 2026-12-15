#!/usr/bin/env bash
# Restaura uma cópia. Uso (como root):  restaurar.sh /opt/sindnorte/backups/sindnorte-AAAAMMDD-HHMMSS.db
# Antes de trocar, guarda o banco ATUAL como "antes-da-restauracao-*.db" (nada se perde).
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Execute como root (sudo)."; exit 1; }
ORIGEM="${1:?Informe o arquivo de backup a restaurar}"
DB=/opt/sindnorte/data/sindnorte.db
[ -f "$ORIGEM" ] || { echo "Arquivo não encontrado: $ORIGEM"; exit 1; }
OK="$(sqlite3 "$ORIGEM" 'PRAGMA integrity_check;' | head -1)"
[ "$OK" = "ok" ] || { echo "A cópia está corrompida ($OK). Nada foi alterado."; exit 1; }
systemctl stop sindnorte
if [ -f "$DB" ]; then cp -p "$DB" "/opt/sindnorte/backups/antes-da-restauracao-$(date +%Y%m%d-%H%M%S).db"; fi
rm -f "$DB-wal" "$DB-shm"
cp "$ORIGEM" "$DB"
chown sindnorte:sindnorte "$DB"; chmod 600 "$DB"
systemctl start sindnorte
sleep 3
systemctl is-active --quiet sindnorte && echo "Restauração concluída e serviço no ar." || { echo "Serviço não subiu: veja journalctl -u sindnorte -n 50"; exit 1; }
