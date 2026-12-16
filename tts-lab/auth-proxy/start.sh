#!/usr/bin/env sh
set -eu
ROOT=/var/services/homes/appuser/tts-lab/auth-proxy
PID="$ROOT/run/proxy.pid"
LOG="$ROOT/logs/proxy.log"
mkdir -p "$ROOT/run" "$ROOT/logs"
if [ -f "$PID" ] && kill -0 "$(/bin/cat "$PID")" 2>/dev/null; then
  echo "TTS unified auth proxy already running pid=$(/bin/cat "$PID")"
  exit 0
fi
nohup /usr/local/bin/node "$ROOT/server.js" >> "$LOG" 2>&1 &
echo "$!" > "$PID"
