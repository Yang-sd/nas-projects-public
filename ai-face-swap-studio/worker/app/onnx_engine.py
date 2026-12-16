"""Fail-closed ONNX Runtime adapter for an explicitly licensed face-swap model.

The project cannot ship identity-model weights. This module owns the runtime
boundary: it verifies the caller's license acknowledgement, selects an
available provider chain deterministically, and exposes a small tensor-in/
tensor-out probe. A model-specific pre/post-processing adapter can be layered
on top without weakening those checks.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class OnnxEngineError(RuntimeError):
    """Raised when the ONNX runtime or model contract is not safe to use."""


@dataclass(frozen=True)
class OnnxRuntimeInfo:
    version: str
    available_providers: tuple[str, ...]
    selected_providers: tuple[str, ...]


@dataclass(frozen=True)
class OnnxModelContract:
    model_id: str
    path: str
    input_names: tuple[str, ...]
    output_names: tuple[str, ...]
    runtime: OnnxRuntimeInfo


def _runtime_module() -> Any:
    try:
        import onnxruntime  # type: ignore[import-not-found]
    except ImportError as exc:
        raise OnnxEngineError("onnxruntime_unavailable") from exc
    return onnxruntime


def select_provider_chain(
    available: tuple[str, ...] | list[str],
    *,
    device: str = "auto",
) -> tuple[str, ...]:
    """Return a deterministic provider chain without inventing unavailable EPs."""

    available_set = set(available)
    normalized = device.strip().lower()
    if normalized in {"coreml", "m1", "apple"}:
        preferred = ("CoreMLExecutionProvider", "CPUExecutionProvider")
    elif normalized in {"cpu", ""}:
        preferred = ("CPUExecutionProvider",)
    else:
        preferred = ("CoreMLExecutionProvider", "CPUExecutionProvider")
    selected = tuple(provider for provider in preferred if provider in available_set)
    if not selected:
        raise OnnxEngineError("provider_unavailable")
    return selected


class OnnxFaceSwapSession:
    """Validated ONNX session boundary for a model-specific face-swap adapter."""

    def __init__(
        self,
        model_id: str,
        model_path: Path,
        *,
        license_acknowledged: bool,
        allow_restricted_models: bool,
        device: str = "auto",
        runtime: Any | None = None,
    ) -> None:
        if not license_acknowledged or not allow_restricted_models:
            raise OnnxEngineError("model_license_blocked")
        path = model_path.expanduser().resolve()
        if not path.is_file():
            raise OnnxEngineError("model_missing")
        self.model_id = model_id
        self.model_path = path
        self.runtime = runtime or _runtime_module()
        available = tuple(str(item) for item in self.runtime.get_available_providers())
        providers = select_provider_chain(available, device=device)
        try:
            self.session = self.runtime.InferenceSession(str(path), providers=list(providers))
        except Exception as exc:  # pragma: no cover - concrete ORT errors vary by platform
            raise OnnxEngineError("session_initialization_failed") from exc
        self.info = OnnxRuntimeInfo(
            version=str(getattr(self.runtime, "__version__", "unknown")),
            available_providers=available,
            selected_providers=providers,
        )
        self.contract = OnnxModelContract(
            model_id=model_id,
            path=str(path),
            input_names=tuple(item.name for item in self.session.get_inputs()),
            output_names=tuple(item.name for item in self.session.get_outputs()),
            runtime=self.info,
        )
        if not self.contract.input_names or not self.contract.output_names:
            raise OnnxEngineError("model_contract_invalid")

    def describe(self) -> dict[str, Any]:
        return {
            "modelId": self.contract.model_id,
            "path": self.contract.path,
            "inputs": list(self.contract.input_names),
            "outputs": list(self.contract.output_names),
            "runtime": {
                "version": self.info.version,
                "availableProviders": list(self.info.available_providers),
                "selectedProviders": list(self.info.selected_providers),
            },
        }

    def infer(self, tensors: Mapping[str, Any]) -> dict[str, Any]:
        """Run a model-specific tensor mapping after validating its input names."""

        missing = [name for name in self.contract.input_names if name not in tensors]
        if missing:
            raise OnnxEngineError("model_input_missing:" + ",".join(missing))
        try:
            values = self.session.run(list(self.contract.output_names), dict(tensors))
        except Exception as exc:  # pragma: no cover - concrete ORT errors vary by model
            raise OnnxEngineError("inference_failed") from exc
        return dict(zip(self.contract.output_names, values, strict=True))
