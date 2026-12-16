from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO

from backend.app.config import Settings, get_settings


class ModelRegistryError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    id: str
    kind: str
    filename: str
    source_url: str | None
    sha256: str
    size_bytes: int
    license: str
    license_url: str
    distribution: str
    used_by: tuple[str, ...]


@dataclass(frozen=True)
class ModelStatus:
    model_id: str
    path: str
    state: str
    installed: bool
    verified: bool
    actual_size_bytes: int | None
    actual_sha256: str | None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ModelRegistry:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.manifest_path = self.settings.resolved_model_manifest_path
        self.model_root = self.settings.resolved_model_root
        self._models = self._read_manifest()

    def _read_manifest(self) -> dict[str, ModelSpec]:
        try:
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ModelRegistryError(f"model_manifest_missing:{self.manifest_path}") from exc
        except json.JSONDecodeError as exc:
            raise ModelRegistryError(f"model_manifest_invalid:{self.manifest_path}") from exc
        if payload.get("version") != 1 or not isinstance(payload.get("models"), list):
            raise ModelRegistryError("model_manifest_schema_invalid")
        models: dict[str, ModelSpec] = {}
        for item in payload["models"]:
            filename = str(item.get("filename", ""))
            if not filename or Path(filename).name != filename:
                raise ModelRegistryError("model_filename_invalid")
            model_id = str(item.get("id", ""))
            if not model_id or model_id in models:
                raise ModelRegistryError("model_id_invalid")
            checksum = str(item.get("sha256", "")).lower()
            if len(checksum) != 64 or any(
                character not in "0123456789abcdef" for character in checksum
            ):
                raise ModelRegistryError(f"model_checksum_invalid:{model_id}")
            models[model_id] = ModelSpec(
                id=model_id,
                kind=str(item.get("kind", "unknown")),
                filename=filename,
                source_url=str(item["sourceUrl"]) if item.get("sourceUrl") else None,
                sha256=checksum,
                size_bytes=int(item.get("sizeBytes", 0)),
                license=str(item.get("license", "unknown")),
                license_url=str(item.get("licenseUrl", "")),
                distribution=str(item.get("distribution", "authorization_required")),
                used_by=tuple(str(value) for value in item.get("usedBy", [])),
            )
        return models

    def list_specs(self) -> list[ModelSpec]:
        return list(self._models.values())

    def get(self, model_id: str) -> ModelSpec:
        try:
            return self._models[model_id]
        except KeyError as exc:
            raise ModelRegistryError(f"model_unknown:{model_id}") from exc

    def path_for(self, model_id: str) -> Path:
        return self.model_root / self.get(model_id).filename

    def verify(self, model_id: str) -> ModelStatus:
        spec = self.get(model_id)
        path = self.path_for(model_id)
        if not path.is_file():
            return ModelStatus(model_id, str(path), "missing", False, False, None, None)
        actual_size = path.stat().st_size
        if actual_size != spec.size_bytes:
            return ModelStatus(
                model_id,
                str(path),
                "size_mismatch",
                True,
                False,
                actual_size,
                None,
            )
        actual_sha256 = _sha256(path)
        verified = actual_sha256 == spec.sha256
        return ModelStatus(
            model_id,
            str(path),
            "ready" if verified else "checksum_mismatch",
            True,
            verified,
            actual_size,
            actual_sha256,
        )

    def install(self, model_id: str) -> ModelStatus:
        spec = self.get(model_id)
        self._check_install_allowed(spec)
        if not spec.source_url:
            raise ModelRegistryError(f"model_download_unavailable:{model_id}")
        self._ensure_space(spec)
        with urllib.request.urlopen(spec.source_url, timeout=60) as response:
            return self._install_stream(spec, response)

    def install_from_file(self, model_id: str, source_path: Path) -> ModelStatus:
        spec = self.get(model_id)
        self._check_install_allowed(spec)
        source = source_path.expanduser().resolve()
        if not source.is_file():
            raise ModelRegistryError(f"model_offline_file_missing:{model_id}")
        self._ensure_space(spec)
        with source.open("rb") as handle:
            return self._install_stream(spec, handle)

    def rollback(self, model_id: str) -> ModelStatus:
        target = self.path_for(model_id)
        backup = target.with_suffix(target.suffix + ".bak")
        if not backup.is_file():
            raise ModelRegistryError(f"model_backup_missing:{model_id}")
        displaced = target.with_suffix(target.suffix + ".rollback")
        displaced.unlink(missing_ok=True)
        try:
            if target.exists():
                os.replace(target, displaced)
            os.replace(backup, target)
            status = self.verify(model_id)
            if not status.verified:
                raise ModelRegistryError(f"model_rollback_invalid:{model_id}")
            if displaced.exists():
                os.replace(displaced, backup)
            return status
        except Exception:
            if target.exists() and not backup.exists():
                os.replace(target, backup)
            if displaced.exists():
                os.replace(displaced, target)
            raise

    def _check_install_allowed(self, spec: ModelSpec) -> None:
        if spec.distribution != "permissive" and not self.settings.allow_restricted_models:
            raise ModelRegistryError(f"model_license_blocked:{spec.id}")

    def _ensure_space(self, spec: ModelSpec) -> None:
        self.model_root.mkdir(parents=True, exist_ok=True)
        target = self.path_for(spec.id)
        current_size = target.stat().st_size if target.exists() else 0
        required = spec.size_bytes + current_size + 16 * 1024 * 1024
        if shutil.disk_usage(self.model_root).free < required:
            raise ModelRegistryError(f"model_insufficient_space:{spec.id}")

    def _install_stream(self, spec: ModelSpec, source: BinaryIO) -> ModelStatus:
        target = self.path_for(spec.id)
        temporary = target.with_suffix(target.suffix + ".part")
        backup = target.with_suffix(target.suffix + ".bak")
        digest = hashlib.sha256()
        try:
            with temporary.open("wb") as handle:
                written = self._copy_and_hash(source, handle, digest)
            if written != spec.size_bytes:
                raise ModelRegistryError(f"model_size_mismatch:{spec.id}")
            if digest.hexdigest() != spec.sha256:
                raise ModelRegistryError(f"model_checksum_mismatch:{spec.id}")
            temporary.chmod(0o600)
            if target.exists():
                backup.unlink(missing_ok=True)
                os.replace(target, backup)
            try:
                os.replace(temporary, target)
                status = self.verify(spec.id)
                if not status.verified:
                    raise ModelRegistryError(f"model_install_invalid:{spec.id}")
                return status
            except Exception:
                target.unlink(missing_ok=True)
                if backup.exists():
                    os.replace(backup, target)
                raise
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _copy_and_hash(source: BinaryIO, destination: BinaryIO, digest: Any) -> int:
        written = 0
        while chunk := source.read(1024 * 1024):
            destination.write(chunk)
            digest.update(chunk)
            written += len(chunk)
        return written

    def describe(self, model_id: str) -> dict[str, Any]:
        spec = self.get(model_id)
        status = self.verify(model_id)
        return {"spec": asdict(spec), "status": asdict(status)}


def engine_capabilities(settings: Settings | None = None) -> list[dict[str, Any]]:
    active_settings = settings or get_settings()
    try:
        detector = ModelRegistry(active_settings).verify(active_settings.face_detector_model_id)
    except ModelRegistryError as exc:
        detector = None
        detector_error = str(exc)
    else:
        detector_error = detector.state
    high_quality_license_ready = bool(
        active_settings.high_quality_model_id
        and active_settings.high_quality_license_acknowledged
        and active_settings.allow_restricted_models
    )
    return [
        {
            "id": "preview",
            "version": "preview-v3",
            "label": "Preview",
            "available": True,
            "reason": None,
            "device": "CPU",
            "estimatedMs": {"min": 400, "max": 1200},
        },
        {
            "id": "landmark_preview",
            "version": "landmark-preview-v1",
            "label": "Landmark Preview",
            "available": bool(detector and detector.verified),
            "reason": None if detector and detector.verified else detector_error,
            "device": "CPU",
            "estimatedMs": {"min": 500, "max": 1500},
        },
        {
            "id": "high_quality",
            "version": "high-quality-v1",
            "label": "High Quality",
            "available": False,
            "reason": (
                "engine_adapter_not_configured"
                if high_quality_license_ready
                else "license_or_model_not_configured"
            ),
            "device": active_settings.gpu_device,
            "estimatedMs": None,
        },
    ]
