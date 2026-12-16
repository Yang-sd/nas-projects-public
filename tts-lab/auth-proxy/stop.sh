#!/usr/bin/env sh
set -eu
PID=/var/services/homes/appuser/tts-lab/auth-proxy/run/proxy.pid
if [ -f "$PID" ]; then
  value=$(/bin/cat "$PID")
  if kill -0 "$value" 2>/dev/null; then kill "$value"; fi
  rm -f "$PID"
fi
