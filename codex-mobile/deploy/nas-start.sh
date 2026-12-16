#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
export PATH=/var/services/homes/appuser/.local/bin:/var/packages/Node.js_v20/target/usr/local/bin:/usr/local/bin:/usr/bin:/bin:$PATH
set -a
. "$ROOT/deploy/nas.env"
set +a
mkdir -p "$ROOT/logs" "$ROOT/run"

if [ -f "$ROOT/run/vite.pid" ] && kill -0 "$(cat "$ROOT/run/vite.pid")" 2>/dev/null; then
  echo "codex-mobile already running (pid $(cat "$ROOT/run/vite.pid"))"
  exit 0
fi

nohup "$ROOT/node_modules/.bin/vite" --host 0.0.0.0 --port 4173 >> "$ROOT/logs/vite.log" 2>&1 &
echo $! > "$ROOT/run/vite.pid"
echo "codex-mobile started (pid $(cat "$ROOT/run/vite.pid"))"
