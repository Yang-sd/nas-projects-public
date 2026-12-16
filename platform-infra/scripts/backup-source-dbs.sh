#!/bin/sh
set -eu

PROJECT_ROOT=${1:?usage: backup-source-dbs.sh PROJECT_ROOT BACKUP_ROOT}
BACKUP_ROOT=${2:?usage: backup-source-dbs.sh PROJECT_ROOT BACKUP_ROOT}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST="$BACKUP_ROOT/$STAMP"
mkdir -p "$DEST"

find "$PROJECT_ROOT" -type f \( -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.db' \) -print |
while IFS= read -r source; do
  relative=${source#"$PROJECT_ROOT"/}
  target="$DEST/$relative"
  mkdir -p "$(dirname "$target")"
  cp -p "$source" "$target"
  if command -v sqlite3 >/dev/null 2>&1; then
    check=$(sqlite3 "$source" 'PRAGMA integrity_check;' 2>/dev/null || true)
    [ "$check" = ok ] || { printf '%s\n' "integrity_check failed: $source" >&2; exit 1; }
  fi
  sha256sum "$target"
done > "$DEST/SHA256SUMS"

printf '%s\n' "Backup created: $DEST"
printf '%s\n' "Source files were not modified or deleted."
