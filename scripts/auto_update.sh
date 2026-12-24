#!/bin/sh
# Updates this folder to the latest master of its git remote and rebuilds the containers.
# Safe to run every few minutes from cron: it does nothing when there is nothing new.
#   - takes a database backup before touching anything
#   - refuses to run if tracked files were edited by hand on the server
#   - waits for the app to become healthy; if it does not, goes back to the previous commit
# Note: a rollback restores the CODE only. Database migrations already applied are not reversed
#       (restore the backup with scripts/restore.sh if you need that).
set -u
# The whole script is one block, so the shell has read all of it before running: git may replace this file mid-run.
{
cd "$(dirname "$0")/.." || exit 1
LOG="update.log"
BRANCH="${UPDATE_BRANCH:-master}"
log() { echo "$(date '+%F %T') $*" >> "$LOG"; echo "$*"; }

exec 9>.update.lock
flock -n 9 || { echo "another update is running"; exit 0; }

git fetch -q origin "$BRANCH" || { log "fetch failed (network or access?)"; exit 1; }
OLD="$(git rev-parse HEAD)"
NEW="$(git rev-parse "origin/$BRANCH")"
[ "$OLD" = "$NEW" ] && exit 0
# a commit that already failed here is not retried until a newer commit arrives
[ "$(cat .update.failed 2>/dev/null)" = "$NEW" ] && exit 0

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "SKIPPED: tracked files were changed on the server; see 'git status'"; exit 1
fi
if ! git merge-base --is-ancestor "$OLD" "$NEW"; then
  log "SKIPPED: server is not an ancestor of origin/$BRANCH (history was rewritten?)"; exit 1
fi

log "updating $OLD -> $NEW"
scripts/backup.sh >> "$LOG" 2>&1 || { log "ABORTED: backup failed, nothing changed"; exit 1; }
git merge -q --ff-only "origin/$BRANCH" || { log "ABORTED: merge failed"; exit 1; }

wait_healthy() {
  i=0
  while [ $i -lt 40 ]; do
    cid="$(docker compose ps -q app 2>/dev/null)"
    st="$([ -n "$cid" ] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null)"
    [ "$st" = "healthy" ] && return 0
    i=$((i+1)); sleep 5
  done
  return 1
}

docker compose up -d --build >> "$LOG" 2>&1
if wait_healthy; then
  rm -f .update.failed
  log "OK: now at $NEW ($(cat VERSION))"
  docker image prune -f >/dev/null 2>&1
  exit 0
fi

log "FAILED: app not healthy, going back to $OLD"
echo "$NEW" > .update.failed
git reset -q --hard "$OLD"
docker compose up -d --build >> "$LOG" 2>&1
wait_healthy && log "rolled back to $OLD, app is healthy" || log "ROLLBACK ALSO UNHEALTHY: check 'docker compose logs app'"
exit 1
}
exit $?
