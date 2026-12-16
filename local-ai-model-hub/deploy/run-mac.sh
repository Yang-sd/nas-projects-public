#!/bin/sh
set -eu
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONPATH="$ROOT_DIR/src"
exec python3 -m local_ai_model_hub \
  --host "${HUB_HOST:-127.0.0.1}" \
  --port "${HUB_PORT:-8130}" \
  --data "${HUB_DATA_PATH:-$ROOT_DIR/data/hub.json}"
