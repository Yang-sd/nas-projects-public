#!/bin/sh
set -eu

provider_id="${CC_SWITCH_PROVIDER_ID:-primary}"
provider_name="${CC_SWITCH_PROVIDER_NAME:-Primary Provider}"
provider_base_url="${CC_SWITCH_PROVIDER_BASE_URL:-https://api.openai.com/v1}"
provider_model="${CC_SWITCH_PROVIDER_MODEL:-gpt-5.4}"
provider_api_format="${CC_SWITCH_PROVIDER_API_FORMAT:-responses}"
listen_address="${CC_SWITCH_LISTEN_ADDRESS:-0.0.0.0}"
listen_port="${CC_SWITCH_LISTEN_PORT:-15722}"
secret_file="${CC_SWITCH_PROVIDER_API_KEY_FILE:-/run/secrets/provider_api_key}"

mkdir -p "$CC_SWITCH_CONFIG_DIR" "$CODEX_HOME"
chmod 0700 "$CC_SWITCH_CONFIG_DIR" "$CODEX_HOME"

if [ -s "$secret_file" ]; then
  if ! cc-switch --app codex provider list 2>/dev/null | grep -Fq "$provider_id"; then
    provider_api_key="$(cat "$secret_file")"
    cc-switch --app codex provider add \
      --id "$provider_id" \
      --name "$provider_name" \
      --base-url "$provider_base_url" \
      --api-key "$provider_api_key" \
      --model "$provider_model" \
      --api-format "$provider_api_format"
    unset provider_api_key
  fi
  cc-switch --app codex provider switch "$provider_id"
else
  printf '%s\n' "cc-switch: provider key is not configured; health endpoint will start but model calls will fail" >&2
fi

exec cc-switch --app codex proxy serve \
  --listen-address "$listen_address" \
  --listen-port "$listen_port"
