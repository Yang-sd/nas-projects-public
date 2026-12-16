from typing import Any, Literal

from backend.app.config import Settings, get_settings
from backend.app.model_registry import ModelRegistry, ModelRegistryError, engine_capabilities

EngineMode = Literal["preview", "landmark_preview", "high_quality"]

ENGINE_VERSIONS: dict[str, str] = {
    "preview": "preview-v3",
    "landmark_preview": "landmark-preview-v1",
    "high_quality": "high-quality-v1",
}
PIPELINE_VERSION = "image-pipeline-v2"


def default_engine_mode(settings: Settings | None = None) -> EngineMode:
    configured = (settings or get_settings()).face_swap_engine
    return configured if configured in ENGINE_VERSIONS else "preview"  # type: ignore[return-value]


def engine_version(mode: str) -> str:
    try:
        return ENGINE_VERSIONS[mode]
    except KeyError as exc:
        raise ValueError(f"engine_unknown:{mode}") from exc


def engine_capability(mode: str, settings: Settings | None = None) -> dict[str, object]:
    for capability in engine_capabilities(settings):
        if capability["id"] == mode:
            return capability
    raise ValueError(f"engine_unknown:{mode}")


def engine_provenance(mode: str, settings: Settings | None = None) -> dict[str, Any]:
    active_settings = settings or get_settings()
    version = engine_version(mode)
    models: list[dict[str, Any]] = []
    if mode == "landmark_preview":
        try:
            registry = ModelRegistry(active_settings)
            spec = registry.get(active_settings.face_detector_model_id)
            status = registry.verify(spec.id)
            models.append(
                {
                    "id": spec.id,
                    "kind": spec.kind,
                    "sha256": spec.sha256,
                    "actualSha256": status.actual_sha256,
                    "license": spec.license,
                    "licenseUrl": spec.license_url,
                    "verified": status.verified,
                }
            )
        except ModelRegistryError as exc:
            models.append(
                {
                    "id": active_settings.face_detector_model_id,
                    "kind": "face_detector",
                    "verified": False,
                    "error": str(exc),
                }
            )
    elif mode == "high_quality" and active_settings.high_quality_model_id:
        models.append(
            {
                "id": active_settings.high_quality_model_id,
                "kind": "identity_swap",
                "verified": False,
            }
        )

    return {
        "schemaVersion": 1,
        "pipelineVersion": PIPELINE_VERSION,
        "engineMode": mode,
        "engineVersion": version,
        "provider": "opencv-cpu" if mode != "high_quality" else active_settings.gpu_device,
        "device": "cpu" if mode != "high_quality" else active_settings.gpu_device,
        "models": models,
        "licenseDecision": {
            "preview": "approved_project_code",
            "landmark_preview": "approved_permissive_model",
            "high_quality": "blocked_pending_authorization",
        }[mode],
    }
