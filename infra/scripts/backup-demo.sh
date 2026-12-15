#!/usr/bin/env bash
set -euo pipefail
umask 077
# Run from the project root; the destination must be outside the repository.
backup_dir=${1:?Usage: backup-demo.sh /absolute/backup/directory}
mkdir -p "$backup_dir"
backup_dir=$(realpath "$backup_dir")
repo_dir=$(pwd -P)
case "$backup_dir/" in "$repo_dir/"*) echo "Use a backup directory outside the repository." >&2; exit 1;; esac
backup_file="$backup_dir/restaurante-$(date -u +%Y%m%dT%H%M%SZ)-$$.dump"
trap 'rm -f -- "$backup_file.partial"' EXIT
docker compose -p restaurante -f infra/demo/compose.yml exec -T db \
  pg_dump --username=restaurante --dbname=restaurante --format=custom > "$backup_file.partial"
test -s "$backup_file.partial"
mv -- "$backup_file.partial" "$backup_file"
sha256sum "$backup_file" > "$backup_file.sha256"
printf '%s\n' "$backup_file"
