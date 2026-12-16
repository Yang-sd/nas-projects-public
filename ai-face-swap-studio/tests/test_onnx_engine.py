from pathlib import Path

import pytest

from worker.app.onnx_engine import OnnxEngineError, OnnxFaceSwapSession, select_provider_chain


class _ValueInfo:
    def __init__(self, name: str) -> None:
        self.name = name


class _Session:
    def __init__(self, path: str, providers: list[str]) -> None:
        self.path = path
        self.providers = providers

    def get_inputs(self) -> list[_ValueInfo]:
        return [_ValueInfo("source"), _ValueInfo("target")]

    def get_outputs(self) -> list[_ValueInfo]:
        return [_ValueInfo("swapped")]

    def run(self, output_names: list[str], tensors: dict[str, object]) -> list[object]:
        assert output_names == ["swapped"]
        return [f"{tensors['source']}->{tensors['target']}"]


class _Runtime:
    __version__ = "1.0-test"

    @staticmethod
    def get_available_providers() -> list[str]:
        return ["CPUExecutionProvider", "CoreMLExecutionProvider"]

    @staticmethod
    def InferenceSession(path: str, providers: list[str]) -> _Session:
        return _Session(path, providers)


def test_provider_chain_prefers_coreml_then_cpu() -> None:
    assert select_provider_chain(
        ["CPUExecutionProvider", "CoreMLExecutionProvider"], device="m1"
    ) == ("CoreMLExecutionProvider", "CPUExecutionProvider")
    assert select_provider_chain(["CPUExecutionProvider"], device="m1") == (
        "CPUExecutionProvider",
    )
    with pytest.raises(OnnxEngineError, match="provider_unavailable"):
        select_provider_chain(["CUDAExecutionProvider"], device="cpu")


def test_session_is_fail_closed_until_license_is_acknowledged(tmp_path: Path) -> None:
    model = tmp_path / "authorized-face-swap.onnx"
    model.write_bytes(b"placeholder")
    with pytest.raises(OnnxEngineError, match="model_license_blocked"):
        OnnxFaceSwapSession(
            "authorized-face-swap",
            model,
            license_acknowledged=False,
            allow_restricted_models=True,
            runtime=_Runtime,
        )


def test_session_describes_provider_and_validates_tensor_contract(tmp_path: Path) -> None:
    model = tmp_path / "authorized-face-swap.onnx"
    model.write_bytes(b"placeholder")
    session = OnnxFaceSwapSession(
        "authorized-face-swap",
        model,
        license_acknowledged=True,
        allow_restricted_models=True,
        device="m1",
        runtime=_Runtime,
    )
    description = session.describe()
    assert description["runtime"]["selectedProviders"] == [
        "CoreMLExecutionProvider",
        "CPUExecutionProvider",
    ]
    assert session.infer({"source": "s", "target": "t"}) == {"swapped": "s->t"}
    with pytest.raises(OnnxEngineError, match="model_input_missing:target"):
        session.infer({"source": "s"})

