#!/bin/sh
set -eu

. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/nas-runtime.sh"
nas_runtime_init
PID_FILE="$NAS_PID_FILE"

RUNNING_PIDS=$(nas_runtime_find_service_pids)
set -- $RUNNING_PIDS
if [ "$#" -gt 1 ]; then
  echo "error: multiple Novel Studio processes found: $RUNNING_PIDS" >&2
  exit 1
elif [ "$#" -eq 1 ] && nas_runtime_is_service_pid "$1" && nas_runtime_is_healthy && nas_runtime_is_protected; then
  PID=$1
  echo "running pid=$PID release=$NAS_SERVICE_ROOT"
  exit 0
elif [ "$#" -eq 1 ] && nas_runtime_is_service_pid "$1"; then
  echo "unhealthy pid=$1"
  exit 1
fi

if nas_runtime_is_healthy; then
  echo "healthy service responds on port 8131, but its process identity could not be verified" >&2
  exit 1
fi

echo "stopped"
exit 1
