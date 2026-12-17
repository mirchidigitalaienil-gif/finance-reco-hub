#!/bin/bash
#
# Nightly backup of the Finance Reco Hub (run by cron on the server, see docs/deploy.md):
# the database as a custom-format dump plus the uploaded files, kept 14 days.
#
# The dump is listed straight after writing: a backup that cannot be read is worse than none.
# Old backups are pruned only after a good one exists, so a run of failures never leaves nothing.
#
set -euo pipefail

HOME_DIR="$HOME/reco-hub"
BACKUP_DIR="$HOME_DIR/backups"
KEEP_DAYS=14
STAMP=$(date +%Y%m%d-%H%M%S)
DB_OUT="$BACKUP_DIR/reco-hub-$STAMP.dump"
FILES_OUT="$BACKUP_DIR/reco-hub-uploads-$STAMP.tar.gz"
compose() { docker compose -p reco-hub --env-file "$HOME_DIR/.env" -f "$HOME_DIR/release/deploy/compose.yaml" "$@"; }

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

compose exec -T db pg_dump -U reco_hub -Fc reco_hub > "$DB_OUT"
compose exec -T db pg_restore --list < "$DB_OUT" > /dev/null   # integrity gate
tar -czf "$FILES_OUT" -C "$HOME_DIR" uploads
tar -tzf "$FILES_OUT" > /dev/null

find "$BACKUP_DIR" -name 'reco-hub-*' -mtime "+$KEEP_DAYS" -delete

echo "$(date -Is) OK $DB_OUT ($(du -h "$DB_OUT" | cut -f1)), uploads ($(du -h "$FILES_OUT" | cut -f1))"
