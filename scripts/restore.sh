#!/bin/sh
# Restore a backup:  scripts/restore.sh backups/judo-XXXX.sql.gz   (replaces ALL current data)
set -e
[ -n "$1" ] && [ -f "$1" ] || { echo "usage: $0 backups/judo-....sql.gz" >&2; exit 1; }
cd "$(dirname "$0")/.."
printf "This REPLACES the current database with %s. Type yes to continue: " "$1"; read a; [ "$a" = yes ] || exit 1
docker compose stop app
gunzip -c "$1" | docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose start app
echo restored
