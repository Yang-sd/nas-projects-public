#!/bin/sh
set -eu

. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/nas-runtime.sh"
nas_runtime_init
ROOT="$NAS_ROOT"
SERVICE_ROOT="$NAS_SERVICE_ROOT"
DATA_ROOT="$ROOT/data"
PID_FILE="$NAS_PID_FILE"
LOG_FILE="$ROOT/logs/novel-studio-fastapi.log"
HEALTH_URL="$NAS_HEALTH_URL"
WEB_ROOT="${NOVEL_WEB_ROOT:-$SERVICE_ROOT/web-vue/dist}"

assert_existing_service_is_protected() {
  if ! nas_runtime_is_protected; then
    echo "Refusing to reuse existing service: anonymous API check did not return HTTP 401." >&2
    exit 1
  fi
}

mkdir -p "$ROOT/logs" "$ROOT/run"

RUNNING_PIDS=$(nas_runtime_find_service_pids)
set -- $RUNNING_PIDS
if [ "$#" -gt 1 ]; then
  echo "Refusing to start: found multiple Novel Studio processes on port 8131: $RUNNING_PIDS" >&2
  exit 1
elif [ "$#" -eq 1 ]; then
  PID=$1
  if ! nas_runtime_is_service_pid "$PID"; then
    echo "Refusing to reuse PID $PID: process identity check failed." >&2
    exit 1
  fi
  if ! nas_runtime_is_healthy; then
    echo "Refusing to start another service: Novel Studio process $PID exists but is unhealthy." >&2
    exit 1
  fi
  assert_existing_service_is_protected
  printf '%s\n' "$PID" > "$PID_FILE"
  echo "AI Novel Studio already running (pid $PID)"
  exit 0
elif nas_runtime_is_healthy; then
  assert_existing_service_is_protected
  echo "Refusing to start: a healthy service is answering on port 8131 but its process identity could not be verified." >&2
  exit 1
fi

cd "$SERVICE_ROOT"
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONPATH="$SERVICE_ROOT/src"
# Keep project-owned, non-secret runtime settings in one handoff file. Shared
# database/Redis secrets remain in platform-infra/.env and are loaded below.
PROJECT_ENV_FILE="${NOVEL_PROJECT_ENV_FILE:-$ROOT/config/novel.env}"
if [ -f "$PROJECT_ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$PROJECT_ENV_FILE"
  set +a
fi
export NOVEL_CODEX_COMMAND="${NOVEL_CODEX_COMMAND:-$HOME/.local/bin/codex}"
export NOVEL_CODEX_MODEL="${NOVEL_CODEX_MODEL:-gpt-5.6-sol}"
export NOVEL_CLAUDE_COMMAND="${NOVEL_CLAUDE_COMMAND:-$HOME/.local/bin/claude}"
export NOVEL_CLAUDE_MODEL="opus"
export NOVEL_CLAUDE_EFFORT="max"
export ANTHROPIC_BASE_URL="${ANTHROPIC_BASE_URL:-http://127.0.0.1:15721}"
export ANTHROPIC_AUTH_TOKEN="${ANTHROPIC_AUTH_TOKEN:-PROXY_MANAGED}"
export CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT="${CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT:-1}"
export NOVEL_AGENT_TIMEOUT_SECONDS="${NOVEL_AGENT_TIMEOUT_SECONDS:-900}"
PYTHON_BIN="$NAS_PYTHON_BIN"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "FastAPI virtual environment not found: $PYTHON_BIN" >&2
  exit 1
fi
if [ ! -f "$WEB_ROOT/index.html" ]; then
  echo "Vue build not found: $WEB_ROOT/index.html" >&2
  exit 1
fi
PLATFORM_ENV_FILE="${PLATFORM_ENV_FILE:-/var/services/homes/appuser/project/platform-infra/.env}"
if [ -f "$PLATFORM_ENV_FILE" ]; then
  PLATFORM_POSTGRES_USER=$(sed -n 's/^PLATFORM_POSTGRES_USER=//p' "$PLATFORM_ENV_FILE")
  PLATFORM_POSTGRES_DB=$(sed -n 's/^PLATFORM_POSTGRES_DB=//p' "$PLATFORM_ENV_FILE")
  PLATFORM_POSTGRES_PORT=$(sed -n 's/^PLATFORM_POSTGRES_PORT=//p' "$PLATFORM_ENV_FILE")
  PLATFORM_POSTGRES_PASSWORD=$(sed -n 's/^PLATFORM_POSTGRES_PASSWORD=//p' "$PLATFORM_ENV_FILE")
  if [ -n "$PLATFORM_POSTGRES_USER" ] && [ -n "$PLATFORM_POSTGRES_DB" ] \
    && [ -n "$PLATFORM_POSTGRES_PORT" ] && [ -n "$PLATFORM_POSTGRES_PASSWORD" ]; then
    export PGPASSWORD="$PLATFORM_POSTGRES_PASSWORD"
    export NOVEL_DATABASE_URL="${NOVEL_DATABASE_URL:-postgresql://${PLATFORM_POSTGRES_USER}@127.0.0.1:${PLATFORM_POSTGRES_PORT}/${PLATFORM_POSTGRES_DB}?options=-csearch_path%3Dnovel}"
  fi
fi
: "${NOVEL_DATABASE_URL:?Set NOVEL_DATABASE_URL from the NAS secret environment before starting the production novel service}"
if [ "${NOVEL_UNIFIED_AUTH_ENABLED:-true}" != "true" ]; then
  echo "Refusing to start: unified login cannot be disabled for the NAS production service." >&2
  exit 1
fi
export NOVEL_UNIFIED_AUTH_ENABLED="true"
export NOVEL_DATABASE_SCHEMA="${NOVEL_DATABASE_SCHEMA:-novel}"
export NOVEL_UNIFIED_AUTH_URL="${NOVEL_UNIFIED_AUTH_URL:-http://127.0.0.1:8091/sso/api/me}"
export NOVEL_UNIFIED_LOGIN_URL="${NOVEL_UNIFIED_LOGIN_URL:-https://gantt.example.com/sso/login}"
export NOVEL_ACCOUNT_CENTER_COOKIE_NAME="${NOVEL_ACCOUNT_CENTER_COOKIE_NAME:-exampleuser_session}"
export NOVEL_PUBLIC_URL="${NOVEL_PUBLIC_URL:-https://novel.example.com}"
export NOVEL_TTS_ENDPOINT="${NOVEL_TTS_ENDPOINT:-http://127.0.0.1:7862}"
export NOVEL_TTS_ARTIFACT_DIR="${NOVEL_TTS_ARTIFACT_DIR:-$DATA_ROOT/tts}"
export NOVEL_TTS_OUTPUT_DIR="${NOVEL_TTS_OUTPUT_DIR:-/var/services/homes/appuser/tts-lab/outputs}"

nohup "$PYTHON_BIN" -m ai_novel_studio.fastapi_main \
  --host 127.0.0.1 \
  --port 8131 \
  --data "$DATA_ROOT/novel-studio.json" \
  --web-root "$WEB_ROOT" \
  >>"$LOG_FILE" 2>&1 </dev/null &
PID=$!
echo "$PID" > "$PID_FILE"

ATTEMPTS=0
while [ "$ATTEMPTS" -lt 120 ]; do
  if nas_runtime_is_service_pid "$PID" && nas_runtime_is_healthy && nas_runtime_is_protected; then
    echo "AI Novel Studio started (pid $PID)"
    exit 0
  fi
  if ! kill -0 "$PID" 2>/dev/null; then
    break
  fi
  ATTEMPTS=$((ATTEMPTS + 1))
  sleep 0.25
done

if kill -0 "$PID" 2>/dev/null; then
  kill "$PID" 2>/dev/null || true
  ATTEMPTS=0
  while kill -0 "$PID" 2>/dev/null && [ "$ATTEMPTS" -lt 20 ]; do
    ATTEMPTS=$((ATTEMPTS + 1))
    sleep 0.2
  done
fi
rm -f "$PID_FILE"
echo "AI Novel Studio failed to start; check $LOG_FILE" >&2
exit 1
