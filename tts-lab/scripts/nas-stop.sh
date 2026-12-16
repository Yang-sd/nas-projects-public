#!/usr/bin/env sh
set -eu

CONTAINER_NAME="${CONTAINER_NAME:-tts-lab}"

if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  docker rm -f "$CONTAINER_NAME" >/dev/null
fi
