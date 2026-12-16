from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _integer(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _secret(path_name: str, env_name: str) -> str:
    secret_path = Path(os.getenv(path_name, "")).expanduser()
    if str(secret_path) not in {"", "."} and secret_path.is_file():
        return secret_path.read_text(encoding="utf-8").strip()
    return os.getenv(env_name, "").strip()


def _boolean(name: str, default: bool) -> bool:
    raw = os.getenv(name, "true" if default else "false").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


def _json_object(name: str, default: dict[str, Any]) -> dict[str, Any]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"{name} must be valid JSON") from error
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    database_path: Path
    workspace_root: Path
    artifact_root: Path
    input_root: Path
    schema_root: Path
    api_token: str
    cc_switch_base_url: str
    cc_switch_internal_token: str
    ollama_base_url: str
    ollama_model: str
    ollama_context_length: int
    ollama_max_document_chars: int
    codex_binary: str
    codex_model: str
    executor_mode: str
    default_timeout_seconds: int
    maximum_timeout_seconds: int
    maximum_queue_size: int
    maximum_request_bytes: int
    maximum_prompt_chars: int
    maximum_input_file_bytes: int
    rate_limit_per_minute: int
    cancellation_grace_seconds: int
    worker_poll_milliseconds: int
    mock_delay_milliseconds: int = 25
    agent_token: str = ""
    codex_safe_sandbox: str = "read-only"
    codex_agent_sandbox: str = "danger-full-access"
    codex_approval_policy: str = "never"
    prompt_root: Path = Path("/app/prompts")
    prompt_version: str = "v1"
    artifact_retention_days: int = 30
    minimum_free_bytes: int = 2_147_483_648
    job_max_attempts: int = 2
    job_retry_backoff_seconds: int = 2
    model_aliases: dict[str, str] | None = None
    fallback_base_url: str = ""
    direct_max_attempts: int = 2
    direct_timeout_seconds: int = 180
    direct_cache_ttl_seconds: int = 3600
    alias_daily_token_limit: int = 1_000_000
    alias_monthly_token_limit: int = 20_000_000
    client_daily_token_limit: int = 2_000_000
    enable_dashboard: bool = True
    database_backend: str = "postgresql"
    database_url: str = ""
    environment: str = "production"

    @classmethod
    def from_env(cls) -> "Settings":
        data_root = Path(os.getenv("AI_HUB_DATA_ROOT", "/data"))
        settings = cls(
            host=os.getenv("AI_HUB_HOST", "0.0.0.0"),
            port=_integer("AI_HUB_PORT", 8080, 1, 65535),
            database_path=Path(
                os.getenv("AI_HUB_DATABASE_PATH", str(data_root / "jobs.sqlite3"))
            ),
            database_backend=os.getenv("AI_HUB_DATABASE_BACKEND", "postgresql").strip().lower(),
            database_url=os.getenv("AI_HUB_DATABASE_URL", "").strip(),
            environment=os.getenv("AI_HUB_ENV", "production").strip().lower(),
            workspace_root=Path(
                os.getenv("AI_HUB_WORKSPACE_ROOT", str(data_root / "workspaces"))
            ),
            artifact_root=Path(
                os.getenv("AI_HUB_ARTIFACT_ROOT", str(data_root / "artifacts"))
            ),
            input_root=Path(os.getenv("AI_HUB_INPUT_ROOT", str(data_root / "inputs"))),
            schema_root=Path(os.getenv("AI_HUB_SCHEMA_ROOT", "/app/schemas")),
            api_token=_secret("AI_HUB_TOKEN_FILE", "AI_HUB_TOKEN"),
            cc_switch_base_url=os.getenv(
                "CC_SWITCH_BASE_URL", "http://cc-switch:15722"
            ).rstrip("/"),
            cc_switch_internal_token=os.getenv(
                "CC_SWITCH_INTERNAL_TOKEN", "cc-switch-internal"
            ),
            ollama_base_url=os.getenv(
                "OLLAMA_BASE_URL", "http://ollama:11434"
            ).rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen3:4b").strip(),
            ollama_context_length=_integer("OLLAMA_CONTEXT_LENGTH", 8192, 2048, 32768),
            ollama_max_document_chars=_integer(
                "OLLAMA_MAX_DOCUMENT_CHARS", 40_000, 1_000, 200_000
            ),
            codex_binary=os.getenv("CODEX_BINARY", "codex"),
            codex_model=os.getenv("CODEX_MODEL", "gpt-5.4"),
            executor_mode=os.getenv("AI_HUB_EXECUTOR", "codex").strip().lower(),
            default_timeout_seconds=_integer("JOB_TIMEOUT_SECONDS", 900, 30, 7200),
            maximum_timeout_seconds=_integer("JOB_MAX_TIMEOUT_SECONDS", 1800, 30, 7200),
            maximum_queue_size=_integer("JOB_MAX_QUEUE", 20, 1, 1000),
            maximum_request_bytes=_integer(
                "AI_HUB_MAX_REQUEST_BYTES", 1_048_576, 1024, 10_485_760
            ),
            maximum_prompt_chars=_integer(
                "AI_HUB_MAX_PROMPT_CHARS", 100_000, 100, 1_000_000
            ),
            maximum_input_file_bytes=_integer(
                "AI_HUB_MAX_INPUT_FILE_BYTES", 10_485_760, 1024, 1_073_741_824
            ),
            rate_limit_per_minute=_integer(
                "AI_HUB_RATE_LIMIT_PER_MINUTE", 60, 1, 10_000
            ),
            cancellation_grace_seconds=_integer(
                "JOB_CANCELLATION_GRACE_SECONDS", 5, 1, 60
            ),
            worker_poll_milliseconds=_integer(
                "JOB_WORKER_POLL_MILLISECONDS", 250, 25, 10_000
            ),
            agent_token=_secret("AI_HUB_AGENT_TOKEN_FILE", "AI_HUB_AGENT_TOKEN"),
            codex_safe_sandbox=os.getenv("CODEX_SAFE_SANDBOX", "read-only").strip(),
            codex_agent_sandbox=os.getenv(
                "CODEX_AGENT_SANDBOX", "danger-full-access"
            ).strip(),
            codex_approval_policy=os.getenv(
                "CODEX_APPROVAL_POLICY", "never"
            ).strip(),
            prompt_root=Path(os.getenv("AI_HUB_PROMPT_ROOT", "/app/prompts")),
            prompt_version=os.getenv("AI_HUB_PROMPT_VERSION", "v1").strip(),
            artifact_retention_days=_integer(
                "AI_HUB_ARTIFACT_RETENTION_DAYS", 30, 1, 3650
            ),
            minimum_free_bytes=_integer(
                "AI_HUB_MINIMUM_FREE_BYTES", 2_147_483_648, 0, 1_099_511_627_776
            ),
            job_max_attempts=_integer("JOB_MAX_ATTEMPTS", 2, 1, 5),
            job_retry_backoff_seconds=_integer(
                "JOB_RETRY_BACKOFF_SECONDS", 2, 0, 300
            ),
            model_aliases={
                str(key): str(value)
                for key, value in _json_object(
                    "AI_HUB_MODEL_ALIASES_JSON",
                    {
                        "news-fast": os.getenv("CODEX_MODEL", "gpt-5.4"),
                        "news-quality": os.getenv("CODEX_MODEL", "gpt-5.4"),
                        "agent-default": os.getenv("CODEX_MODEL", "gpt-5.4"),
                    },
                ).items()
            },
            fallback_base_url=os.getenv(
                "CC_SWITCH_FALLBACK_BASE_URL", ""
            ).rstrip("/"),
            direct_max_attempts=_integer("DIRECT_MAX_ATTEMPTS", 2, 1, 5),
            direct_timeout_seconds=_integer(
                "DIRECT_TIMEOUT_SECONDS", 180, 5, 600
            ),
            direct_cache_ttl_seconds=_integer(
                "DIRECT_CACHE_TTL_SECONDS", 3600, 0, 604800
            ),
            alias_daily_token_limit=_integer(
                "ALIAS_DAILY_TOKEN_LIMIT", 1_000_000, 1_000, 2_000_000_000
            ),
            alias_monthly_token_limit=_integer(
                "ALIAS_MONTHLY_TOKEN_LIMIT", 20_000_000, 1_000, 2_000_000_000
            ),
            client_daily_token_limit=_integer(
                "CLIENT_DAILY_TOKEN_LIMIT", 2_000_000, 1_000, 2_000_000_000
            ),
            enable_dashboard=_boolean("AI_HUB_ENABLE_DASHBOARD", True),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.database_backend not in {"sqlite", "postgresql"}:
            raise ValueError("AI_HUB_DATABASE_BACKEND must be sqlite or postgresql")
        if self.environment not in {"development", "production"}:
            raise ValueError("AI_HUB_ENV must be development or production")
        if self.environment == "production" and self.database_backend != "postgresql":
            raise ValueError("Production AI Hub must use the shared PostgreSQL backend")
        if self.database_backend == "postgresql" and not self.database_url:
            raise ValueError("AI_HUB_DATABASE_URL is required when PostgreSQL is enabled")
        if self.executor_mode not in {"codex", "ollama", "mock"}:
            raise ValueError("AI_HUB_EXECUTOR must be codex, ollama, or mock")
        if not self.api_token:
            raise ValueError("AI hub API token is required")
        if len(self.api_token) < 24:
            raise ValueError("AI hub API token must contain at least 24 characters")
        if not self.cc_switch_base_url.startswith(("http://", "https://")):
            raise ValueError("CC_SWITCH_BASE_URL must be an HTTP URL")
        if not self.ollama_base_url.startswith(("http://", "https://")):
            raise ValueError("OLLAMA_BASE_URL must be an HTTP URL")
        if not self.ollama_model:
            raise ValueError("OLLAMA_MODEL is required")
        if self.default_timeout_seconds > self.maximum_timeout_seconds:
            raise ValueError("JOB_TIMEOUT_SECONDS cannot exceed JOB_MAX_TIMEOUT_SECONDS")
        if self.codex_safe_sandbox not in {
            "read-only",
            "workspace-write",
            "danger-full-access",
        }:
            raise ValueError("CODEX_SAFE_SANDBOX is invalid")
        if self.codex_agent_sandbox != "danger-full-access":
            raise ValueError("CODEX_AGENT_SANDBOX must be danger-full-access")
        if self.codex_approval_policy not in {"never", "on-request", "untrusted"}:
            raise ValueError("CODEX_APPROVAL_POLICY is invalid")
        if self.agent_token and len(self.agent_token) < 32:
            raise ValueError("AI hub Agent token must contain at least 32 characters")
        if not self.prompt_version:
            raise ValueError("AI_HUB_PROMPT_VERSION is required")
        if not self.model_aliases:
            raise ValueError("At least one model alias is required")
        if self.fallback_base_url and not self.fallback_base_url.startswith(
            ("http://", "https://")
        ):
            raise ValueError("CC_SWITCH_FALLBACK_BASE_URL must be an HTTP URL")

    def ensure_directories(self) -> None:
        for path in (
            self.database_path.parent,
            self.workspace_root,
            self.artifact_root,
            self.input_root,
        ):
            path.mkdir(parents=True, exist_ok=True)
