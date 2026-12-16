import hashlib
import json
from pathlib import Path

from PIL import Image

from scripts.validate_benchmark_dataset import validate_dataset


def test_dataset_validator_checks_hashes_licenses_and_media(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    face = tmp_path / "face.png"
    Image.new("RGB", (32, 32), (80, 110, 130)).save(source)
    Image.new("RGB", (32, 32), (190, 150, 120)).save(face)

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "sourcePortraits": [{"title": "Test", "license": "Public domain"}],
                "cases": [
                    {
                        "id": "case-1",
                        "mediaType": "image",
                        "source": {
                            "path": source.name,
                            "sha256": digest(source),
                            "license": "Public domain",
                        },
                        "face": {
                            "path": face.name,
                            "sha256": digest(face),
                            "license": "Public domain",
                        },
                        "difficultyTags": ["frontal"],
                        "hardFailures": ["wrong_target_face"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    result = validate_dataset(
        manifest,
        tmp_path,
        minimum_images=1,
        minimum_motion=0,
        required_tags={"frontal"},
    )
    assert result["valid"] is True

    source.write_bytes(b"corrupt")
    invalid = validate_dataset(
        manifest,
        tmp_path,
        minimum_images=1,
        minimum_motion=0,
        required_tags=set(),
    )
    assert invalid["valid"] is False
    assert any(error.startswith("sha256:case-1:source") for error in invalid["errors"])
