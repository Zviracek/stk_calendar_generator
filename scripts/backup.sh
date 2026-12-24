#!/bin/sh
# Database backup -> backups/judo-YYYYmmdd-HHMMSS.sql.gz   (run from anywhere; needs docker compose)
set -e
cd "$(dirname "$0")/.."
mkdir -p backups
f="backups/judo-$(date +%Y%m%d-%H%M%S).sql.gz"
docker compose exec -T db sh -c 'pg_dump --clean --if-exists -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$f"
test -s "$f" || { echo "backup is empty, something is wrong" >&2; rm -f "$f"; exit 1; }
echo "$f"
