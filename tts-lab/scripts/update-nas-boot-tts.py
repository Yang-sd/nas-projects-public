from pathlib import Path


path = Path("/usr/local/etc/rc.d/deploy-projects.sh")
text = path.read_text()
backup = path.with_name(path.name + ".bak.20260514-tts")
backup.write_text(text)

text = text.replace(
    '''PROJECT_ROOT="/var/services/homes/appuser/project"
GANTT_DIR="$PROJECT_ROOT/resource-planning-gantt"
TUNNEL_DIR="$PROJECT_ROOT/cloudflared"
LOG_DIR="$PROJECT_ROOT/logs"
''',
    '''PROJECT_ROOT="/var/services/homes/appuser/project"
GANTT_DIR="$PROJECT_ROOT/resource-planning-gantt"
TUNNEL_DIR="$PROJECT_ROOT/cloudflared"
TTS_DIR="/var/services/homes/appuser/tts-lab"
TTS_TUNNEL_DIR="$TTS_DIR/cloudflared"
LOG_DIR="$PROJECT_ROOT/logs"
''',
)

text = text.replace(
    '''  if [ ! -x "$TUNNEL_DIR/start.sh" ]; then
    log "missing cloudflared start script: $TUNNEL_DIR/start.sh"
    exit 1
  fi

  log "starting gantt"
''',
    '''  if [ ! -x "$TUNNEL_DIR/start.sh" ]; then
    log "missing cloudflared start script: $TUNNEL_DIR/start.sh"
    exit 1
  fi

  if [ ! -x "$TTS_DIR/scripts/nas-start.sh" ]; then
    log "missing tts start script: $TTS_DIR/scripts/nas-start.sh"
    exit 1
  fi

  if [ ! -x "$TTS_TUNNEL_DIR/start.sh" ]; then
    log "missing tts cloudflared start script: $TTS_TUNNEL_DIR/start.sh"
    exit 1
  fi

  log "starting gantt"
''',
)

text = text.replace(
    '''  sleep 3

  log "starting cloudflared"
  as_deploy "cd $TUNNEL_DIR && ./start.sh" >> "$BOOT_LOG" 2>&1 || {
    log "cloudflared start failed"
    exit 1
  }

  log "startup finished"
''',
    '''  sleep 3

  log "starting tts lab"
  (cd "$TTS_DIR" && BUILD_IMAGE=auto ./scripts/nas-start.sh) >> "$BOOT_LOG" 2>&1 || {
    log "tts lab start failed"
    exit 1
  }

  sleep 3

  log "starting cloudflared"
  as_deploy "cd $TUNNEL_DIR && ./start.sh" >> "$BOOT_LOG" 2>&1 || {
    log "cloudflared start failed"
    exit 1
  }

  log "starting tts cloudflared"
  as_deploy "cd $TTS_TUNNEL_DIR && ./start.sh" >> "$BOOT_LOG" 2>&1 || {
    log "tts cloudflared start failed"
    exit 1
  }

  log "startup finished"
''',
)

text = text.replace(
    '''  if [ -x "$TUNNEL_DIR/stop.sh" ]; then
    as_deploy "cd $TUNNEL_DIR && ./stop.sh" >> "$BOOT_LOG" 2>&1 || true
  fi
  if [ -x "$GANTT_DIR/scripts/nas-lite-stop.sh" ]; then
    as_deploy "cd $GANTT_DIR && ./scripts/nas-lite-stop.sh" >> "$BOOT_LOG" 2>&1 || true
  fi
''',
    '''  if [ -x "$TTS_TUNNEL_DIR/stop.sh" ]; then
    as_deploy "cd $TTS_TUNNEL_DIR && ./stop.sh" >> "$BOOT_LOG" 2>&1 || true
  fi
  if [ -x "$TUNNEL_DIR/stop.sh" ]; then
    as_deploy "cd $TUNNEL_DIR && ./stop.sh" >> "$BOOT_LOG" 2>&1 || true
  fi
  if [ -x "$TTS_DIR/scripts/nas-stop.sh" ]; then
    (cd "$TTS_DIR" && ./scripts/nas-stop.sh) >> "$BOOT_LOG" 2>&1 || true
  fi
  if [ -x "$GANTT_DIR/scripts/nas-lite-stop.sh" ]; then
    as_deploy "cd $GANTT_DIR && ./scripts/nas-lite-stop.sh" >> "$BOOT_LOG" 2>&1 || true
  fi
''',
)

text = text.replace(
    "resource-planning|gantt|gunicorn|cloudflared",
    "resource-planning|gantt|gunicorn|cloudflared|tts-lab",
)

path.write_text(text)
path.chmod(0o755)
