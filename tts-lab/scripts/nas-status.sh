#!/usr/bin/env sh
set -eu

CONTAINER_NAME="${CONTAINER_NAME:-tts-lab}"

docker ps -a --filter "name=$CONTAINER_NAME" --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'

if docker ps --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  curl -fsS --max-time 5 http://127.0.0.1:7860 >/dev/null && echo "http://127.0.0.1:7860 ok"
fi
