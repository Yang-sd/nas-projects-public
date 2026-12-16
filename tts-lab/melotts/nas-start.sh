#!/usr/bin/env sh
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
VENV_DIR="${MELO_VENV_DIR:-$ROOT_DIR/../melo-venv}"
MODEL_HOME="${MELO_MODEL_HOME:-$ROOT_DIR/../models/melotts-zh-female/huggingface}"
PORT="${MELO_PORT:-8888}"

if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "MeloTTS virtualenv is missing: $VENV_DIR" >&2
  exit 1
fi

export HF_HOME="$MODEL_HOME"
export HUGGINGFACE_HUB_CACHE="$MODEL_HOME/hub"
export TRANSFORMERS_CACHE="$MODEL_HOME/transformers"
export MELO_MODEL_ROOT="$MODEL_HOME/hub/models--myshell-ai--MeloTTS-Chinese"
export NLTK_DATA="${NLTK_DATA:-$ROOT_DIR/nltk_data}"
export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
export TOKENIZERS_PARALLELISM=false
export GRADIO_ANALYTICS_ENABLED=False

exec "$VENV_DIR/bin/uvicorn" melo-service:app --host 127.0.0.1 --port "$PORT"
