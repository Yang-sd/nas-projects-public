#!/bin/sh
set -eu

token_source="${AI_HUB_TOKEN_SOURCE_FILE:-/run/secrets/ai_hub_token}"
token_copy=/tmp/ai_hub_token

# Production news data must stay in the shared PostgreSQL database. Requiring
# the DSN here prevents an accidental SQLite fallback after a redeploy.
: "${AI_NEWS_DATABASE_URL:?AI_NEWS_DATABASE_URL must be set for production news storage}"

cp "$token_source" "$token_copy"
chmod 0444 "$token_copy"
export AI_HUB_TOKEN_FILE="$token_copy"

# Production news is private by default. Local tests can explicitly opt out
# with AI_NEWS_UNIFIED_AUTH_ENABLED=false before starting the service.
: "${AI_NEWS_UNIFIED_AUTH_ENABLED:=true}"
export AI_NEWS_UNIFIED_AUTH_ENABLED

exec su-exec ai-news:ai-news python3 -m ai_news serve
