from __future__ import annotations

import json
import os
import signal
import threading
from pathlib import Path

from .config import Settings
from .http_api import create_server
from .service import JobService


def drop_privileges() -> None:
    if os.geteuid() != 0:
        return
    os.environ.pop("AI_HUB_TOKEN", None)
    os.environ.pop("AI_HUB_AGENT_TOKEN", None)
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)
    os.umask(0o077)


def write_codex_config(settings: Settings) -> None:
    codex_home = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex")))
    codex_home.mkdir(parents=True, exist_ok=True)
    codex_home.chmod(0o700)
    values = {
        "model": settings.codex_model,
        "reasoning": os.getenv("CODEX_REASONING_EFFORT", "medium"),
        "approval": settings.codex_approval_policy,
        "base_url": os.getenv(
            "CC_SWITCH_CODEX_BASE_URL", "http://cc-switch:15722/v1"
        ),
    }
    config = (
        'model_provider = "cc_switch"\n'
        f"model = {json.dumps(values['model'])}\n"
        f"model_reasoning_effort = {json.dumps(values['reasoning'])}\n"
        f"approval_policy = {json.dumps(values['approval'])}\n\n"
        "[model_providers.cc_switch]\n"
        'name = "CC Switch Internal"\n'
        f"base_url = {json.dumps(values['base_url'])}\n"
        'wire_api = "responses"\n'
        "requires_openai_auth = false\n"
        'env_key = "OPENAI_API_KEY"\n'
    )
    config_path = codex_home / "config.toml"
    config_path.write_text(config, encoding="utf-8")
    config_path.chmod(0o600)


def main() -> None:
    settings = Settings.from_env()
    drop_privileges()
    write_codex_config(settings)
    service = JobService(settings)
    server = create_server(settings, service)
    stopping = threading.Event()

    def stop(_signum: int, _frame: object) -> None:
        if stopping.is_set():
            return
        stopping.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    service.start()
    worker_failed = threading.Event()

    def supervise_worker() -> None:
        while not stopping.wait(1):
            if service.worker_healthy():
                continue
            worker_failed.set()
            print(json.dumps({"event": "worker.stopped_unexpectedly"}), flush=True)
            server.shutdown()
            return

    supervisor = threading.Thread(
        target=supervise_worker, name="worker-supervisor", daemon=True
    )
    supervisor.start()
    print(
        json.dumps(
            {
                "event": "service.started",
                "host": settings.host,
                "port": server.server_port,
                "executor": settings.executor_mode,
                "model": (
                    settings.ollama_model
                    if settings.executor_mode == "ollama"
                    else settings.codex_model
                ),
            }
        ),
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        stopping.set()
        service.stop()
        supervisor.join(timeout=2)
        server.server_close()
        print(json.dumps({"event": "service.stopped"}), flush=True)
    if worker_failed.is_set():
        raise RuntimeError("job worker stopped unexpectedly")


if __name__ == "__main__":
    main()
