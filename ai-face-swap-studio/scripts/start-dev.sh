#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/storage/data/logs" "$ROOT/.run"
cd "$ROOT"
if [[ -f .run/api.pid ]] && kill -0 "$(cat .run/api.pid)" 2>/dev/null; then echo "API already running"; else nohup .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload > storage/data/logs/api.log 2>&1 & echo $! > .run/api.pid; fi
if [[ -f .run/web.pid ]] && kill -0 "$(cat .run/web.pid)" 2>/dev/null; then echo "Web already running"; else nohup pnpm --dir frontend dev --host 127.0.0.1 --port 5173 > storage/data/logs/web.log 2>&1 & echo $! > .run/web.pid; fi
echo "Face Studio: http://127.0.0.1:5173"
