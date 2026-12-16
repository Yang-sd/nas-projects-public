#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ENV_FILE="${ENV_FILE:-$ROOT/.env.nas}"
COMPOSE_FILE="$ROOT/compose.nas.yaml"

if [ ! -f "$ENV_FILE" ]; then
  echo "Missing $ENV_FILE; copy .env.nas.example and fill the NAS values." >&2
  exit 1
fi

DOCKER_BIN=${DOCKER_BIN:-$(command -v docker || true)}
if [ -z "$DOCKER_BIN" ]; then
  for candidate in /usr/local/bin/docker /var/packages/ContainerManager/target/usr/bin/docker; do
    if [ -x "$candidate" ]; then DOCKER_BIN="$candidate"; break; fi
  done
fi
if [ -z "$DOCKER_BIN" ]; then
  echo "Container Manager Docker executable not found." >&2
  exit 1
fi

COMPOSE_ARGS="--env-file $ENV_FILE -f $COMPOSE_FILE"
if "$DOCKER_BIN" compose version >/dev/null 2>&1; then
  set -- "$DOCKER_BIN" compose $COMPOSE_ARGS
else
  COMPOSE_BIN=${COMPOSE_BIN:-$(command -v docker-compose || true)}
  [ -n "$COMPOSE_BIN" ] || COMPOSE_BIN=/var/packages/ContainerManager/target/usr/bin/docker-compose
  [ -x "$COMPOSE_BIN" ] || { echo "Docker Compose executable not found." >&2; exit 1; }
  set -- "$COMPOSE_BIN" $COMPOSE_ARGS
fi

if ! "$DOCKER_BIN" network inspect nas-platform-internal >/dev/null 2>&1; then
  echo "Missing external network nas-platform-internal. Start platform-infra first." >&2
  exit 1
fi

"$@" up -d --build
"$@" ps
echo "Waiting for health check; model download can take a long time on first boot."
"$@" logs --tail=80 qwen3-tts
