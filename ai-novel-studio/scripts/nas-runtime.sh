#!/bin/sh

nas_runtime_init() {
  NAS_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
  NAS_SERVICE_ROOT="$NAS_ROOT"
  if [ -L "$NAS_ROOT/current" ]; then
    NAS_SERVICE_ROOT=$(CDPATH= cd -- "$NAS_ROOT/current" && pwd -P) || return 1
  elif [ -d "$NAS_ROOT/.migration-vue-fastapi-20261002/web-vue/dist" ]; then
    NAS_SERVICE_ROOT="$NAS_ROOT/.migration-vue-fastapi-20261002"
  fi
  NAS_PID_FILE="$NAS_ROOT/run/novel-studio.pid"
  NAS_HEALTH_URL="http://127.0.0.1:8131/healthz"
  NAS_AUTH_CHECK_URL="http://127.0.0.1:8131/v1/projects"
  NAS_PYTHON_BIN="${NOVEL_PYTHON_BIN:-$NAS_SERVICE_ROOT/.venv/bin/python}"
}

nas_runtime_is_service_pid() {
  case "${1:-}" in
    ''|*[!0-9]*) return 1 ;;
  esac
  [ -r "/proc/$1/cmdline" ] || return 1
  [ "$(readlink -f "/proc/$1/cwd")" = "$NAS_SERVICE_ROOT" ] || return 1
  [ "$(readlink -f "/proc/$1/exe")" = "$(readlink -f "$NAS_PYTHON_BIN")" ] || return 1
  # The same Synology home is mounted under /var/services and /volume1.
  tr '\000' '\n' < "/proc/$1/cmdline" | awk '
    NR==2 && $0=="-m" {n++}
    NR==3 && $0=="ai_novel_studio.fastapi_main" {n++}
    NR==4 && $0=="--host" {n++}
    NR==5 && $0=="127.0.0.1" {n++}
    NR==6 && $0=="--port" {n++}
    NR==7 && $0=="8131" {n++}
    END {exit n!=6}'
}

nas_runtime_find_service_pids() {
  # Do not rely on a potentially truncated ps command line or a stale PID file.
  for pid in $(ps -eo pid=,comm= | awk '$2 ~ /^python/ {print $1}'); do
    if nas_runtime_is_service_pid "$pid"; then echo "$pid"; fi
  done
}

nas_runtime_is_healthy() {
  curl -fsS --max-time 3 "$NAS_HEALTH_URL" >/dev/null 2>&1
}

nas_runtime_is_protected() {
  NAS_STATUS=$(curl --silent --max-time 5 --header 'Accept: application/json' \
    --output /dev/null --write-out '%{http_code}' "$NAS_AUTH_CHECK_URL" || true)
  [ "$NAS_STATUS" = "401" ]
}
