#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-$ROOT/backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DEST/$STAMP"
if [[ -f "$ROOT/storage/database/app.db" ]]; then cp "$ROOT/storage/database/app.db" "$DEST/$STAMP/app.db"; fi
tar -czf "$DEST/$STAMP/media.tar.gz" -C "$ROOT/storage" data
printf '{"createdAt":"%s","version":"0.1.0"}\n' "$(date -u +%FT%TZ)" > "$DEST/$STAMP/manifest.json"
echo "$DEST/$STAMP"
