#!/bin/sh
# usage: e2e/run.sh editor_test.js   -> starts Postgres + the app, runs the node script, stops everything
HERE="$(cd "$(dirname "$0")" && pwd)"
python3 "$HERE/serve.py" > "$HERE/serve.log" 2>&1 & SPID=$!
for i in $(seq 1 60); do grep -q READY "$HERE/serve.log" 2>/dev/null && break; sleep 1; done
grep -q READY "$HERE/serve.log" || { echo "server failed:"; tail -20 "$HERE/serve.log"; kill $SPID; exit 1; }
cd "$HERE" && timeout "${T:-240}" node "$@"; RC=$?
kill $SPID 2>/dev/null; exit $RC
