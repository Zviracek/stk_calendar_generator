#!/bin/sh
# Runs on every container start: wait for Postgres -> migrate -> seed -> start the app.
set -e
cd "$(dirname "$0")/.."
python -m scripts.wait_for_db
alembic upgrade head
python -m scripts.bootstrap
exec "$@"
