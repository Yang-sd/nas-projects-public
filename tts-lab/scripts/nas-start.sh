#!/usr/bin/env sh
set -eu

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE_NAME="${IMAGE_NAME:-tts-lab:latest}"
CONTAINER_NAME="${CONTAINER_NAME:-tts-lab}"
PORT_BIND="${PORT_BIND:-127.0.0.1:7860:7860}"
BUILD_IMAGE="${BUILD_IMAGE:-auto}"
PROXY_URL="${PROXY_URL:-http://172.17.0.1:7891}"
NO_PROXY_VALUE="${NO_PROXY_VALUE:-localhost,127.0.0.1,::1,.local,.lan,10.0.0.0/8,172.16.0.0/12,192.0.2.10/16}"
DOCKER="${DOCKER:-/usr/local/bin/docker}"

mkdir -p \
  "$ROOT_DIR/cache" \
  "$ROOT_DIR/outputs" \
  "$ROOT_DIR/checkpoints" \
  "$ROOT_DIR/models/coqui" \
  "$ROOT_DIR/run" \
  "$ROOT_DIR/logs"

if [ "$BUILD_IMAGE" = "1" ] || { [ "$BUILD_IMAGE" = "auto" ] && ! "$DOCKER" image inspect "$IMAGE_NAME" >/dev/null 2>&1; }; then
  "$DOCKER" build -t "$IMAGE_NAME" "$ROOT_DIR"
else
  echo "using existing image $IMAGE_NAME"
fi

if "$DOCKER" ps -a --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  "$DOCKER" rm -f "$CONTAINER_NAME" >/dev/null
fi

"$DOCKER" run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  --health-cmd='curl --noproxy "*" -fsS --max-time 5 -o /dev/null http://127.0.0.1:7860/' \
  --health-interval=60s \
  --health-timeout=8s \
  --health-start-period=90s \
  --health-retries=3 \
  --shm-size=2g \
  -p "$PORT_BIND" \
  -e CACHE_DIR=/app/cache \
  -e OUTPUT_DIR=/app/outputs \
  -e HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}" \
  -e HF_HUB_ENABLE_HF_TRANSFER=0 \
  -e SUNO_USE_SMALL_MODELS=True \
  -e TOKENIZERS_PARALLELISM=false \
  -e OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}" \
  -e HTTP_PROXY="$PROXY_URL" \
  -e HTTPS_PROXY="$PROXY_URL" \
  -e ALL_PROXY="$PROXY_URL" \
  -e http_proxy="$PROXY_URL" \
  -e https_proxy="$PROXY_URL" \
  -e all_proxy="$PROXY_URL" \
  -e NO_PROXY="$NO_PROXY_VALUE" \
  -e no_proxy="$NO_PROXY_VALUE" \
  -v "$ROOT_DIR/cache:/app/cache" \
  -v "$ROOT_DIR/outputs:/app/outputs" \
  -v "$ROOT_DIR/checkpoints:/app/checkpoints" \
  -v "$ROOT_DIR/models/coqui:/root/.local/share/tts" \
  "$IMAGE_NAME" >/dev/null

"$DOCKER" ps --filter "name=$CONTAINER_NAME" --format 'running {{.Names}} {{.Status}} {{.Ports}}'
