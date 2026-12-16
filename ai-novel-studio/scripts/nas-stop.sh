#!/bin/sh
set -eu

. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/nas-runtime.sh"
nas_runtime_init
PID_FILE="$NAS_PID_FILE"

RUNNING_PIDS=$(nas_runtime_find_service_pids)
set -- $RUNNING_PIDS
if [ "$#" -eq 0 ]; then
  if nas_runtime_is_healthy; then
    echo "Refusing to stop: port 8131 belongs to an unverified process." >&2
    exit 1
  fi
  if [ -f "$PID_FILE" ]; then
    rm -f "$PID_FILE"
  fi
  echo "AI Novel Studio is not running"
  exit 0
fi
if [ "$#" -gt 1 ]; then
  echo "Refusing to stop: found multiple Novel Studio processes: $RUNNING_PIDS" >&2
  exit 1
fi

PID=$1
if ! nas_runtime_is_service_pid "$PID"; then
  echo "Refusing to stop PID $PID: process identity check failed." >&2
  exit 1
fi

kill "$PID"
ATTEMPTS=0
while nas_runtime_is_service_pid "$PID" && [ "$ATTEMPTS" -lt 30 ]; do
  ATTEMPTS=$((ATTEMPTS + 1))
  sleep 0.2
done
if nas_runtime_is_service_pid "$PID"; then
  echo "AI Novel Studio did not stop after SIGTERM (pid $PID)" >&2
  exit 1
fi
echo "AI Novel Studio stopped (pid $PID)"
rm -f "$PID_FILE"
