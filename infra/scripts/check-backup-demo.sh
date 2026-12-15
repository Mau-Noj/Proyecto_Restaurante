#!/usr/bin/env bash
set -euo pipefail
# Restore into a NEW disposable database. Never restore over the live database.
backup_file=${1:?Usage: check-backup-demo.sh /path/to/backup.dump}
test -r "$backup_file"
sha256sum --check "$backup_file.sha256"
restore_db="restaurante_restore_check_$(date -u +%Y%m%d%H%M%S)_$$"
compose=(docker compose -p restaurante -f infra/demo/compose.yml)
"${compose[@]}" exec -T db createdb -U restaurante "$restore_db"
cleanup() { "${compose[@]}" exec -T db dropdb -U restaurante --if-exists "$restore_db"; }
trap cleanup EXIT
"${compose[@]}" exec -T db pg_restore -U restaurante --dbname="$restore_db" \
  --exit-on-error --single-transaction --no-owner < "$backup_file"
"${compose[@]}" exec -T db psql -U restaurante --dbname="$restore_db" -v ON_ERROR_STOP=1 \
  -c 'SELECT COUNT(*) AS users FROM accounts_user;' \
  -c 'SELECT COUNT(*) AS bills FROM payments_bill;' \
  -c 'SELECT COUNT(*) AS migrations FROM django_migrations;'
echo 'Backup restored and queried successfully in an isolated database.'
