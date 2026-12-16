#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PID_FILE="$ROOT/run/vite.pid"
if [ ! -f "$PID_FILE" ]; then
  echo "codex-mobile is not running"
  exit 0
fi

PID=$(cat "$PID_FILE")
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  echo "codex-mobile stopped (pid $PID)"
else
  echo "codex-mobile pid $PID is not running"
fi
rm -f "$PID_FILE"
