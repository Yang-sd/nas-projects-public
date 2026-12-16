#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SOURCE="${1:?backup directory required}"
[[ -f "$SOURCE/manifest.json" ]] || { echo "Invalid backup"; exit 1; }
"$ROOT/scripts/stop-all.sh"
mkdir -p "$ROOT/storage/database"
[[ -f "$SOURCE/app.db" ]] && cp "$SOURCE/app.db" "$ROOT/storage/database/app.db"
[[ -f "$SOURCE/media.tar.gz" ]] && tar -xzf "$SOURCE/media.tar.gz" -C "$ROOT/storage"
echo "Restore complete"
