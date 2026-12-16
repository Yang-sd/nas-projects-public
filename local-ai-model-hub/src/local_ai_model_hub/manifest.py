from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from collections.abc import Callable


class ManifestValidationError(ValueError):
    pass


REQUIRED_FIELDS = (
    "modelId", "providerId", "version", "capabilities", "runtimeId",
    "status", "weightsSha256", "files", "licenseReviewId",
)


def validate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise ManifestValidationError("manifest must be an object")
    missing = [field for field in REQUIRED_FIELDS if field not in manifest]
    if missing:
        raise ManifestValidationError("manifest_missing:" + ",".join(missing))
    if not str(manifest["modelId"]).strip() or not str(manifest["version"]).strip():
        raise ManifestValidationError("model_id_and_version_required")
    if not isinstance(manifest["capabilities"], list) or not manifest["capabilities"]:
        raise ManifestValidationError("capabilities_required")
    if not isinstance(manifest["files"], list):
        raise ManifestValidationError("files_must_be_list")
    for item in manifest["files"]:
        if not isinstance(item, dict) or not item.get("path") or not item.get("sha256") or not isinstance(item.get("bytes"), int):
            raise ManifestValidationError("file_entry_invalid")
        if str(item["path"]).startswith("/") or ".." in str(item["path"]).split("/"):
            raise ManifestValidationError("file_path_unsafe")
    if manifest["status"] == "active" and not manifest["weightsSha256"]:
        raise ManifestValidationError("active_manifest_requires_weight_hash")
    return manifest


def verify_manifest_files(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Verify every manifest file's size/hash without following unsafe paths."""

    validate_manifest(manifest)
    checked = []
    for item in manifest["files"]:
        path = (root / item["path"]).resolve()
        if root.resolve() not in path.parents:
            raise ManifestValidationError("file_path_escapes_root")
        if not path.is_file():
            raise ManifestValidationError("file_missing:" + item["path"])
        size = path.stat().st_size
        if size != item["bytes"]:
            raise ManifestValidationError("file_size_mismatch:" + item["path"])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise ManifestValidationError("file_hash_mismatch:" + item["path"])
        checked.append({"path": item["path"], "bytes": size, "sha256": digest})
    return {"files": checked, "weightsSha256": manifest.get("weightsSha256"), "signature": manifest.get("signature")}


def verify_manifest_signature(manifest: dict[str, Any], verifier: Callable[[dict[str, Any]], bool] | None) -> None:
    if manifest.get("status") == "active" and (verifier is None or not verifier(manifest)):
        raise ManifestValidationError("active_manifest_signature_unverified")
