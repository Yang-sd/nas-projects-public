"""Safe adapters for invoking the user's locally installed AI CLIs.

The web application never accepts a command from the browser.  It selects one
of the two allow-listed providers below, while executable paths and model
defaults can be configured by the process environment on each machine.
"""

from __future__ import annotations

import os
import codecs
import json
import selectors
import shlex
import shutil
import subprocess
import time
from urllib.request import Request, urlopen
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence


class AIProviderError(RuntimeError):
    """Base class for local provider failures."""


class AIProviderUnavailable(AIProviderError):
    """The provider executable is not installed or cannot be executed."""


class AIProviderTimeout(AIProviderError):
    """The provider did not finish before the configured timeout."""


class AIProviderExecutionError(AIProviderError):
    """The provider exited unsuccessfully."""


def friendly_provider_error(error: BaseException) -> tuple[str, str]:
    """Return a stable public error code and a user-facing Chinese message.

    Provider stderr can contain credentials, reconnect traces, and CLI internals.
    Keep those details in server-side diagnostics, but never expose them through
    the job/SSE response shown in the browser.
    """

    raw = str(error or "").strip()
    normalized = raw.lower()
    if "insufficient_balance" in normalized or "insufficient account balance" in normalized:
        return (
            "ai_insufficient_balance",
            "当前 AI 渠道余额不足，请补充余额或切换其他渠道。",
        )
    if "ai_output_json_required" in normalized:
        return (
            "ai_output_json_required",
            "模型返回格式不符合要求，请重试或切换模型。",
        )
    # Normalization errors are generated after JSON parsing (for example an
    # invalid storyBible shape), so they do not contain the generic
    # `json_required` marker. Keep them distinguishable from provider outages.
    if normalized.startswith((
        "outline_",
        "enrich_",
        "chapter_",
        "review_",
        "logic_check_",
        "note_rewrite_",
        "ai_output_",
    )):
        return "ai_output_invalid", "模型返回内容无法通过结构校验，请重试或切换模型。"
    if "bubblewrap" in normalized:
        return (
            "ai_runtime_dependency_missing",
            "当前 Codex 运行环境缺少必要依赖，请切换其他渠道或修复运行环境。",
        )
    if isinstance(error, AIProviderTimeout) or "timeout" in normalized or "timed out" in normalized:
        return "ai_provider_timeout", "AI 生成超时，请稍后重试或切换模型。"
    if isinstance(error, AIProviderUnavailable) or "executable_not_found" in normalized:
        return "ai_provider_unavailable", "AI 渠道当前不可用，请检查服务连接或切换其他渠道。"
    if "json_required" in normalized or "output_invalid" in normalized:
        return "ai_output_invalid", "模型返回内容无法解析，请重试或切换模型。"
    return "ai_provider_failed", "AI 生成失败，请重试或切换其他渠道。"


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str | None
    duration_ms: int


@dataclass(frozen=True)
class ProviderStatus:
    id: str
    label: str
    available: bool
    executable: str
    model: str | None
    description: str
    error: str | None = None

    def as_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "available": self.available,
            "executable": self.executable,
            "model": self.model,
            "description": self.description,
            "error": self.error,
        }


def _parse_command(value: str | Sequence[str] | None, fallback: str) -> list[str]:
    if value is None:
        return [fallback]
    if isinstance(value, str):
        parsed = shlex.split(value)
    else:
        parsed = [str(item) for item in value]
    if not parsed or any("\x00" in item for item in parsed):
        raise ValueError("provider_command_invalid")
    return parsed


def _resolve_executable(command: Sequence[str]) -> str | None:
    executable = command[0]
    path = Path(executable).expanduser()
    if path.is_absolute() or "/" in executable:
        resolved = path.resolve()
        return str(resolved) if resolved.is_file() and os.access(resolved, os.X_OK) else None
    return shutil.which(executable)


class LocalCLIProvider:
    """Common subprocess implementation shared by Codex and Claude."""

    provider_id = "local"
    label = "本地 AI"
    description = "通过本机命令行运行"
    default_models: tuple[str, ...] = ()
    default_efforts: tuple[str, ...] = ()

    def __init__(
        self,
        *,
        command: str | Sequence[str] | None = None,
        model: str | None = None,
        timeout_seconds: float = 180.0,
        cwd: Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self.command = _parse_command(command, self.provider_id)
        self.model = model.strip() if model and model.strip() else None
        self.timeout_seconds = max(5.0, float(timeout_seconds))
        self.cwd = cwd.expanduser().resolve() if cwd else None
        self.environment = dict(environment or {})

    def _command_for_prompt(self, model: str | None = None, effort: str | None = None) -> list[str]:
        raise NotImplementedError

    def _status_error(self) -> str | None:
        if _resolve_executable(self.command) is None:
            return "executable_not_found"
        if self.cwd and not self.cwd.is_dir():
            return "working_directory_not_found"
        return None

    def _accept_output_on_nonzero_exit(self) -> bool:
        return False

    def status(self) -> ProviderStatus:
        try:
            error = self._status_error()
        except Exception:
            error = "status_check_failed"
        return ProviderStatus(
            id=self.provider_id,
            label=self.label,
            available=error is None,
            executable=self.command[0],
            model=self.model,
            description=self.description,
            error=error,
        )

    def generate(self, prompt: str, *, model: str | None = None, effort: str | None = None) -> ProviderResult:
        return self._run(prompt, model=model, effort=effort)

    def generate_stream(
        self, prompt: str, on_chunk: Callable[[str], None], *, model: str | None = None, effort: str | None = None
    ) -> ProviderResult:
        return self._run(prompt, on_chunk=on_chunk, model=model, effort=effort)

    def _run(
        self,
        prompt: str,
        *,
        on_chunk: Callable[[str], None] | None = None,
        model: str | None = None,
        effort: str | None = None,
    ) -> ProviderResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("ai_prompt_required")
        executable = _resolve_executable(self.command)
        if executable is None:
            raise AIProviderUnavailable(f"{self.provider_id}:executable_not_found")
        if self.cwd and not self.cwd.is_dir():
            raise AIProviderUnavailable(f"{self.provider_id}:working_directory_not_found")

        selected_model = str(model or self.model or "").strip() or None
        argv = self._command_for_prompt(selected_model, effort)
        argv[0] = executable
        environment = os.environ.copy()
        environment.update(self.environment)
        environment.setdefault("NO_COLOR", "1")
        environment.setdefault("TERM", "dumb")
        started = time.monotonic()
        process: subprocess.Popen[bytes] | None = None
        selector: selectors.BaseSelector | None = None
        try:
            process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self.cwd) if self.cwd else None,
                env=environment,
                shell=False,
            )
            assert process.stdin is not None
            assert process.stdout is not None
            assert process.stderr is not None
            try:
                process.stdin.write(prompt.encode("utf-8"))
                process.stdin.close()
            except BrokenPipeError:
                process.stdin.close()

            selector = selectors.DefaultSelector()
            streams = {
                process.stdout: "stdout",
                process.stderr: "stderr",
            }
            for stream, name in streams.items():
                selector.register(stream, selectors.EVENT_READ, name)
            decoders = {
                "stdout": codecs.getincrementaldecoder("utf-8")(errors="replace"),
                "stderr": codecs.getincrementaldecoder("utf-8")(errors="replace"),
            }
            stdout_chunks: list[str] = []
            stderr_chunks: list[str] = []
            while streams:
                elapsed = time.monotonic() - started
                if elapsed >= self.timeout_seconds:
                    process.kill()
                    process.wait()
                    raise AIProviderTimeout(
                        f"{self.provider_id}:timeout_after_{self.timeout_seconds:g}s"
                    )
                events = selector.select(min(0.25, self.timeout_seconds - elapsed))
                for event, _mask in events:
                    name = event.data
                    data = os.read(event.fd, 8192)
                    if not data:
                        selector.unregister(event.fileobj)
                        streams.pop(event.fileobj, None)
                        continue
                    text = decoders[name].decode(data)
                    if name == "stdout":
                        stdout_chunks.append(text)
                        if on_chunk and text:
                            on_chunk(text)
                    else:
                        stderr_chunks.append(text)
            stdout_tail = decoders["stdout"].decode(b"", final=True)
            stderr_tail = decoders["stderr"].decode(b"", final=True)
            if stdout_tail:
                stdout_chunks.append(stdout_tail)
                if on_chunk:
                    on_chunk(stdout_tail)
            if stderr_tail:
                stderr_chunks.append(stderr_tail)
            returncode = process.wait()
        except OSError as exc:
            if isinstance(exc, (BrokenPipeError, ConnectionError)):
                raise AIProviderExecutionError(f"{self.provider_id}:pipe_failed") from exc
            raise AIProviderUnavailable(f"{self.provider_id}:launch_failed") from exc
        finally:
            if selector is not None:
                selector.close()
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
            if process is not None:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()

        duration_ms = int((time.monotonic() - started) * 1000)
        stdout = "".join(stdout_chunks)
        stderr = "".join(stderr_chunks).strip()
        if returncode != 0:
            if stdout.strip() and self._accept_output_on_nonzero_exit():
                return ProviderResult(
                    text=stdout,
                    model=selected_model,
                    duration_ms=duration_ms,
                )
            # Keep the actual subprocess return code when stderr is empty.  The
            # old name here was undefined and masked the provider's real error
            # with a secondary NameError.
            detail = stderr[-1_000:] if stderr else f"exit_{returncode}"
            raise AIProviderExecutionError(f"{self.provider_id}:{detail}")
        if not stdout.strip():
            detail = stderr[-1_000:] if stderr else "empty_output"
            raise AIProviderExecutionError(f"{self.provider_id}:{detail}")
        if len(stdout) > 4_000_000:
            raise AIProviderExecutionError(f"{self.provider_id}:output_too_large")
        return ProviderResult(text=stdout, model=selected_model, duration_ms=duration_ms)


class CodexProvider(LocalCLIProvider):
    provider_id = "codex"
    label = "Codex"
    description = "本机 Codex 非交互生成；只读沙箱，不写入项目文件"
    default_models = ("gpt-5.6-sol", "gpt-6.1-sol", "gpt-6-astra", "gpt-6-luna")
    default_efforts = ("low", "medium", "high", "xhigh", "max")

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            command=kwargs.pop("command", os.environ.get("NOVEL_CODEX_COMMAND")),
            model=kwargs.pop("model", os.environ.get("NOVEL_CODEX_MODEL")),
            **kwargs,
        )

    def _command_for_prompt(self, model: str | None = None, effort: str | None = None) -> list[str]:
        command = list(self.command)
        if len(command) < 2 or command[1] != "exec":
            command.append("exec")
        options = [
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--color",
            "never",
        ]
        selected_model = model or self.model
        if selected_model:
            options.extend(["--model", selected_model])
        if effort:
            options.extend(["-c", f"model_reasoning_effort={effort}"])
        return [command[0], *command[1:], *options, "-"]


class ClaudeProvider(LocalCLIProvider):
    provider_id = "claude"
    label = "Claude"
    description = "本机 Claude 非交互生成；禁用工具调用，不修改项目文件"
    default_models = (
        "opus",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-4-5-20251001",
        "claude-fable-5-1",
    )
    default_efforts = ("low", "medium", "high", "xhigh", "max")

    def __init__(self, **kwargs: Any) -> None:
        effort = kwargs.pop("effort", os.environ.get("NOVEL_CLAUDE_EFFORT", "high"))
        self.effort = str(effort or "").strip().lower() or None
        if self.effort not in {None, "low", "medium", "high", "xhigh", "max"}:
            raise ValueError("claude_effort_invalid")
        super().__init__(
            command=kwargs.pop("command", os.environ.get("NOVEL_CLAUDE_COMMAND")),
            model=kwargs.pop("model", os.environ.get("NOVEL_CLAUDE_MODEL")),
            **kwargs,
        )

    def _command_for_prompt(self, model: str | None = None, effort: str | None = None) -> list[str]:
        command = list(self.command)
        options = [
            "--bare",
            "--print",
            "--output-format",
            "text",
            "--no-session-persistence",
            "--permission-mode",
            "plan",
            "--tools",
            "",
        ]
        selected_model = model or self.model
        if selected_model:
            options.extend(["--model", selected_model])
        selected_effort = str(effort or self.effort or "").strip().lower() or None
        if selected_effort:
            options.extend(["--effort", selected_effort])
        return [command[0], *command[1:], *options]

    def _accept_output_on_nonzero_exit(self) -> bool:
        return True


class ProviderRegistry:
    """Allow-listed provider registry used by the HTTP service."""

    ALLOWED_IDS = ("codex", "claude")

    def __init__(
        self,
        providers: Mapping[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
        cwd: Path | None = None,
    ) -> None:
        timeout = timeout_seconds
        if timeout is None:
            try:
                timeout = float(os.environ.get("NOVEL_AGENT_TIMEOUT_SECONDS", "180"))
            except ValueError:
                timeout = 180.0
        configured = dict(providers or {})
        common = {"timeout_seconds": timeout, "cwd": cwd}
        self._providers: dict[str, Any] = {
            "codex": configured.get("codex") or CodexProvider(**common),
            "claude": configured.get("claude") or ClaudeProvider(**common),
        }
        self._model_cache: dict[str, tuple[float, list[str]]] = {}
        self._model_cache_ttl = 300.0

    def get(self, provider_id: str) -> Any:
        normalized = str(provider_id or "").strip().lower()
        if normalized not in self.ALLOWED_IDS:
            raise ValueError("ai_provider_invalid")
        return self._providers[normalized]

    def model_options(self, provider_id: str) -> list[str]:
        provider = self.get(provider_id)
        configured = os.environ.get(f"NOVEL_{str(provider_id).upper()}_MODELS", "")
        values = [item.strip() for item in configured.split(",") if item.strip()]
        discovered = self._discover_models(provider_id)
        values.extend(discovered)
        if not values:
            values = list(getattr(provider, "default_models", ()))
        current = str(getattr(provider, "model", "") or "").strip()
        unique = list(dict.fromkeys(values))
        unique.sort(key=self._model_sort_key, reverse=True)
        if current:
            unique = [current] + [item for item in unique if item != current]
        return unique[:5]

    def _discover_models(self, provider_id: str) -> list[str]:
        now = time.monotonic()
        cached = self._model_cache.get(provider_id)
        if cached and now - cached[0] < self._model_cache_ttl:
            return cached[1]
        endpoint = os.environ.get(
            f"NOVEL_{str(provider_id).upper()}_MODELS_ENDPOINT",
            "http://127.0.0.1:15721/v1/models" if provider_id == "claude" else "http://127.0.0.1:15722/v1/models",
        )
        models: list[str] = []
        try:
            request = Request(endpoint, headers={"Accept": "application/json"})
            with urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            for item in payload.get("data", []) if isinstance(payload, dict) else []:
                model_id = item.get("id") if isinstance(item, dict) else item
                if isinstance(model_id, str) and model_id.strip():
                    models.append(model_id.strip())
        except Exception:
            models = []
        models = sorted(set(models), key=self._model_sort_key, reverse=True)[:20]
        self._model_cache[provider_id] = (now, models)
        return models

    @staticmethod
    def _model_sort_key(model: str) -> tuple[Any, ...]:
        import re
        parts: list[Any] = []
        for token in re.split(r"(\d+(?:\.\d+)?)", model.lower()):
            if token.isdigit() or re.fullmatch(r"\d+\.\d+", token):
                parts.append((1, float(token)))
            else:
                parts.append((0, token))
        return tuple(parts)

    def effort_options(self, provider_id: str) -> list[str]:
        return list(getattr(self.get(provider_id), "default_efforts", ()))

    def statuses(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for provider_id in self.ALLOWED_IDS:
            provider = self._providers[provider_id]
            try:
                status = provider.status() if hasattr(provider, "status") else None
            except Exception:
                result.append({
                    "id": provider_id,
                    "label": getattr(provider, "label", provider_id.title()),
                    "available": False,
                    "executable": getattr(provider, "provider_id", provider_id),
                    "model": getattr(provider, "model", None),
                    "description": getattr(provider, "description", "Provider 状态检查失败"),
                    "error": "status_check_failed",
                })
                continue
            if isinstance(status, ProviderStatus):
                record = status.as_record()
                record["models"] = self.model_options(provider_id)
                record["defaultModel"] = status.model or (record["models"][0] if record["models"] else None)
                record["efforts"] = self.effort_options(provider_id)
                record["defaultEffort"] = getattr(provider, "effort", None)
                result.append(record)
            elif isinstance(status, Mapping):
                record = {
                    "id": provider_id,
                    "label": getattr(provider, "label", provider_id.title()),
                    "available": False,
                    "executable": getattr(provider, "provider_id", provider_id),
                    "model": getattr(provider, "model", None),
                    "description": getattr(provider, "description", "本地 Provider"),
                    "error": "status_unknown",
                }
                record.update(dict(status))
                record["id"] = provider_id
                record["models"] = self.model_options(provider_id)
                record["defaultModel"] = record.get("model") or (record["models"][0] if record["models"] else None)
                record["efforts"] = self.effort_options(provider_id)
                record["defaultEffort"] = getattr(provider, "effort", None)
                result.append(record)
            else:
                record = {
                    "id": provider_id,
                    "label": provider_id.title(),
                    "available": True,
                    "executable": provider_id,
                    "model": None,
                    "description": "注入的测试 Provider",
                    "error": None,
                }
                record["models"] = self.model_options(provider_id)
                record["defaultModel"] = record["models"][0] if record["models"] else None
                record["efforts"] = self.effort_options(provider_id)
                record["defaultEffort"] = None
                result.append(record)
        return result
