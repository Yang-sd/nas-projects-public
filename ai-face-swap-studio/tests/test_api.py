import json
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from backend.app.config import get_settings
from backend.app.database import Base, engine
from backend.app.main import app


def test_health_and_dashboard_use_unified_response() -> None:
    with TestClient(app) as client:
        health = client.get("/healthz")
        dashboard = client.get("/api/v1/dashboard")

    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["data"]["status"] == "healthy"
    assert dashboard.status_code == 200
    assert dashboard.json()["data"] == {
        "faces": 0,
        "uploads": 0,
        "creations": 0,
        "activeTasks": 0,
    }
    system = client.get("/api/v1/system/status").json()["data"]
    assert system["activeEngine"] == "preview"
    assert system["privateLocalMode"] is True
    assert system["releaseScope"] == "private_local"
    assert system["engines"][0]["available"] is True
    assert system["engines"][2]["available"] is False


def test_unavailable_engine_is_rejected_before_queueing() -> None:
    output = BytesIO()
    Image.new("RGB", (32, 32), (120, 130, 140)).save(output, format="PNG")
    with TestClient(app) as client:
        source = client.post(
            "/api/v1/assets/upload?name=source.png&purpose=source",
            content=output.getvalue(),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["asset"]
        face = client.post(
            "/api/v1/assets/upload?name=face.png&purpose=face_source",
            content=output.getvalue(),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["face"]
        response = client.post(
            "/api/v1/swap-tasks",
            json={
                "source_asset_ids": [source["id"]],
                "face_profile_id": face["id"],
                "engine_mode": "high_quality",
            },
        )

    assert response.status_code == 409
    assert response.json()["error"]["message"].startswith("Engine is unavailable")


def test_unknown_api_route_uses_unified_error() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/missing")

    assert response.status_code == 404
    assert response.json()["ok"] is False
    assert response.json()["error"]["code"] == "http_error"


def test_database_schema_is_created() -> None:
    with TestClient(app):
        tables = set(inspect(engine).get_table_names())

    assert {
        "users",
        "assets",
        "face_profiles",
        "face_profile_states",
        "swap_tasks",
        "task_artifacts",
        "task_stage_traces",
        "tool_runs",
        "workspace_preferences",
        "creations",
        "creation_states",
        "app_settings",
    }.issubset(tables)


def test_schema_compiles_for_postgresql() -> None:
    dialect = postgresql.dialect()
    statements = [
        str(CreateTable(table).compile(dialect=dialect)) for table in Base.metadata.sorted_tables
    ]
    assert len(statements) == 12
    assert all("CREATE TABLE" in statement for statement in statements)


def test_creations_list_uses_pagination_shape() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/creations?limit=8")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "items": [],
        "total": 0,
        "counts": {"all": 0, "image": 0, "video": 0, "gif": 0, "favorites": 0},
    }
    assert response.json()["meta"]["nextCursor"] is None


def test_creation_contract_rejects_invalid_cursor_and_unknown_id() -> None:
    with TestClient(app) as client:
        invalid_cursor = client.get("/api/v1/creations?cursor=-1")
        unknown = client.get("/api/v1/creations/does-not-exist")

    assert invalid_cursor.status_code == 422
    assert invalid_cursor.json()["ok"] is False
    assert invalid_cursor.json()["error"]["code"] == "validation_error"
    assert unknown.status_code == 404
    assert unknown.json()["ok"] is False
    assert unknown.json()["error"]["code"] == "http_error"


def test_asset_upload_delete_and_restore_flow() -> None:
    png = BytesIO()
    Image.new("RGB", (2, 3), (30, 60, 90)).save(png, format="PNG")
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/assets/upload?name=sample.png&purpose=source",
            content=png.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        asset_id = upload.json()["data"]["asset"]["id"]
        active = client.get("/api/v1/assets")
        deleted = client.delete(f"/api/v1/assets/{asset_id}")
        trash = client.get("/api/v1/assets?trash=true")
        restored = client.post(f"/api/v1/assets/{asset_id}/restore")

    assert upload.status_code == 200
    assert upload.json()["data"]["asset"]["width"] == 2
    assert upload.json()["data"]["asset"]["height"] == 3
    assert active.json()["data"]["total"] == 1
    assert deleted.json()["data"]["deleted"] == [asset_id]
    assert trash.json()["data"]["counts"]["trash"] == 1
    assert restored.json()["data"]["restored"] == [asset_id]


def test_face_candidate_contract_is_model_gated() -> None:
    png = BytesIO()
    Image.new("RGB", (32, 32), (30, 60, 90)).save(png, format="PNG")
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/assets/upload?name=candidates.png&purpose=source",
            content=png.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        asset_id = upload.json()["data"]["asset"]["id"]
        response = client.get(f"/api/v1/assets/{asset_id}/face-candidates")

    assert response.status_code in {200, 409}
    if response.status_code == 200:
        payload = response.json()["data"]
        assert payload["assetId"] == asset_id
        assert isinstance(payload["candidates"], list)
    else:
        assert response.json()["error"]["code"] == "face_detector_unavailable"


def test_face_upload_rename_and_default_flow() -> None:
    png = BytesIO()
    Image.new("RGB", (4, 4), (120, 90, 70)).save(png, format="PNG")
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/assets/upload?name=person.png&purpose=face_source",
            content=png.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        face_id = upload.json()["data"]["face"]["id"]
        renamed = client.patch(f"/api/v1/faces/{face_id}", json={"name": "Primary face"})
        defaulted = client.post(f"/api/v1/faces/{face_id}/default")
        listed = client.get("/api/v1/faces")
        deleted = client.delete(f"/api/v1/faces/{face_id}")

    assert upload.status_code == 200
    assert upload.json()["data"]["face"]["status"] == "ready"
    assert renamed.json()["data"]["name"] == "Primary face"
    assert defaulted.json()["data"]["isDefault"] is True
    assert listed.json()["data"]["total"] == 1
    assert deleted.json()["data"]["deleted"] == [face_id]


def test_corrupt_or_mismatched_images_are_rejected_before_persistence() -> None:
    jpeg = BytesIO()
    Image.new("RGB", (8, 8), (100, 120, 140)).save(jpeg, format="JPEG")
    with TestClient(app) as client:
        corrupt = client.post(
            "/api/v1/assets/upload?name=broken.png&purpose=source",
            content=b"\x89PNG\r\n\x1a\ntruncated",
            headers={"Content-Type": "image/png"},
        )
        mismatched = client.post(
            "/api/v1/assets/upload?name=disguised.png&purpose=source",
            content=jpeg.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        listed = client.get("/api/v1/assets")

    assert corrupt.status_code == 422
    assert corrupt.json()["error"]["code"] == "invalid_image_content"
    assert corrupt.json()["error"]["details"]["recovery"]
    assert mismatched.status_code == 422
    assert mismatched.json()["error"]["code"] == "image_format_mismatch"
    assert listed.json()["data"]["total"] == 0


def test_image_tools_preferences_resources_and_export() -> None:
    output = BytesIO()
    Image.new("RGB", (24, 24), (220, 210, 190)).save(output, format="PNG")
    with TestClient(app) as client:
        source = client.post(
            "/api/v1/assets/upload?name=tool.png&purpose=source",
            content=output.getvalue(),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["asset"]
        tool = client.post("/api/v1/tools/cartoonize", json={"asset_id": source["id"]})
        preferences = client.put(
            "/api/v1/preferences",
            json={
                "theme": "dark",
                "language": "zh-CN",
                "watermark_enabled": True,
            },
        )
        resources = client.get("/api/v1/resources")
        exported = client.get("/api/v1/data/export")

    assert tool.status_code == 200
    assert tool.json()["data"]["width"] == 24
    assert preferences.json()["data"]["watermarkEnabled"] is True
    assert resources.json()["data"]["concurrencyLimit"] == 1
    assert exported.headers["content-type"] == "application/zip"


def test_benchmark_reports_are_summarized_without_local_paths() -> None:
    benchmark_root = get_settings().resolved_benchmark_root
    benchmark_root.mkdir(parents=True, exist_ok=True)
    sample_path = benchmark_root / "sample.png"
    Image.new("RGB", (12, 12), (80, 110, 140)).save(sample_path)
    report_path = benchmark_root / "latest.json"
    report_path.write_text(
        json.dumps(
            {
                "runId": "run-1",
                "createdAt": "2026-08-09T00:00:00+00:00",
                "engineVersion": "preview-v3",
                "pipelineVersion": "image-pipeline-v2",
                "provenance": {
                    "provider": "opencv-cpu",
                    "device": "cpu",
                    "models": [{"id": "yunet"}],
                },
                "datasetCase": {"id": "public-case", "difficultyTags": ["low_light"]},
                "inputs": {"sourceSize": [1024, 768]},
                "iterations": [
                    {
                        "outputPath": str(sample_path),
                        "error": None,
                    }
                ],
                "summary": {
                    "runs": 5,
                    "successCount": 5,
                    "failureCount": 0,
                    "totalMs": {"p50": 580.5, "p95": 610.2},
                    "peakRssBytes": {"max": 400_000_000},
                    "stageP95Ms": {"detecting": 40.5},
                },
            }
        ),
        encoding="utf-8",
    )
    suite_path = benchmark_root / "suites" / "suite-1" / "summary.json"
    suite_path.parent.mkdir(parents=True, exist_ok=True)
    suite_path.write_text(
        json.dumps(
            {
                "suiteRunId": "suite-1",
                "updatedAt": "2026-08-09T01:00:00+00:00",
                "summary": {
                    "engines": {
                        "landmark-preview-v1": {
                            "cases": 3,
                            "successfulCases": 2,
                            "failedCases": 1,
                            "caseP50Ms": 700,
                            "caseP95Ms": 900,
                            "peakRssBytes": 700_000_000,
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/benchmarks")
        items = response.json()["data"]["items"]
        single = next(item for item in items if item["reportName"] == "latest.json")
        sample = client.get(single["sampleUrl"])

    suite = next(item for item in items if item["reportName"] == "suites/suite-1")
    assert single["p95Ms"] == 610.2
    assert single["provider"] == "opencv-cpu"
    assert single["modelIds"] == ["yunet"]
    assert single["difficultyTags"] == ["low_light"]
    assert single["stageP95Ms"] == {"detecting": 40.5}
    assert sample.status_code == 200
    assert sample.headers["content-type"] == "image/png"
    assert suite["failureCount"] == 1
    assert suite["p95Ms"] == 900
    assert str(benchmark_root) not in json.dumps(items)


def test_performance_estimate_uses_measured_upper_bucket_and_rejects_excess() -> None:
    with TestClient(app) as client:
        estimate = client.get(
            "/api/v1/performance/estimate",
            params={
                "width": 1500,
                "height": 1000,
                "faces": 3,
                "output_format": "webp",
                "preset": "balanced",
            },
        )
        too_many = client.get(
            "/api/v1/performance/estimate",
            params={"width": 1000, "height": 800, "faces": 5, "preset": "fast"},
        )
        oversized = client.get(
            "/api/v1/performance/estimate",
            params={"width": 9000, "height": 500, "faces": 1},
        )

    value = estimate.json()["data"]
    assert estimate.status_code == 200
    assert value["status"] == "pass"
    assert value["measuredBucket"] == {"maxSide": 2048, "faces": 4, "format": "webp"}
    assert value["p95Ms"] == 1378.092
    assert value["presetContract"]["blendMode"] == "seamless"
    assert value["presetContract"]["provider"] == "opencv-cpu"
    assert value["queueDepth"] == 0
    assert value["queueDelayP95Ms"] == 0
    assert value["totalP95Ms"] == value["p95Ms"]
    assert value["modelStrategy"] == "conservative_upper_measured_bucket"
    assert too_many.json()["data"]["errorCode"] == "face_budget_exceeded"
    assert oversized.json()["data"]["errorCode"] == "image_budget_exceeded"


def test_performance_estimate_includes_active_queue_work() -> None:
    output = BytesIO()
    Image.new("RGB", (180, 220), (100, 130, 150)).save(output, format="PNG")
    with TestClient(app) as client:
        source = client.post(
            "/api/v1/assets/upload?name=eta-source.png&purpose=source",
            content=output.getvalue(),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["asset"]
        face = client.post(
            "/api/v1/assets/upload?name=eta-face.png&purpose=face_source",
            content=output.getvalue(),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["face"]
        client.post(
            "/api/v1/swap-tasks",
            json={
                "source_asset_ids": [source["id"]],
                "face_profile_id": face["id"],
                "engine_mode": "preview",
                "output_format": "png",
            },
        )
        value = client.get(
            "/api/v1/performance/estimate",
            params={"width": 180, "height": 220, "faces": 1, "output_format": "png"},
        ).json()["data"]

    assert value["queueDepth"] == 1
    assert value["queueDelayP50Ms"] > 0
    assert value["totalP50Ms"] == value["p50Ms"] + value["queueDelayP50Ms"]
