#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/storage/data/logs" "$ROOT/.run"
cd "$ROOT"
if [[ -f .run/worker.pid ]] && kill -0 "$(cat .run/worker.pid)" 2>/dev/null; then echo "Worker already running"; exit 0; fi
nohup .venv/bin/python -m worker.app.main > storage/data/logs/worker.log 2>&1 & echo $! > .run/worker.pid
echo "Worker started"
