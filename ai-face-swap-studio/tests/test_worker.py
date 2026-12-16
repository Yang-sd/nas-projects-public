import subprocess
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.database import SessionLocal, init_database
from backend.app.main import app
from backend.app.models import Creation, SwapTask, TaskStageTrace, TaskStatus
from backend.app.tasks import _cache_key
from worker.app import engine_runtime
from worker.app import main as worker_main
from worker.app.main import run_once
from worker.app.media_engine import run_gif_engine


def test_worker_can_scan_empty_queue() -> None:
    init_database()
    assert run_once() == 0


def test_priority_aging_eventually_overtakes_new_high_priority_task() -> None:
    now = datetime.now(UTC)
    aged = SimpleNamespace(
        created_at=now - timedelta(seconds=330),
        settings_snapshot={"priority": 0},
    )
    recent = SimpleNamespace(
        created_at=now,
        settings_snapshot={"priority": 10},
    )

    assert worker_main.effective_task_priority(aged, now) == 11
    assert worker_main.effective_task_priority(recent, now) == 10


def image_bytes(color: tuple[int, int, int]) -> bytes:
    output = BytesIO()
    Image.new("RGB", (180, 220), color).save(output, format="PNG")
    return output.getvalue()


def submit_image_task(client: TestClient, suffix: str = "fault") -> str:
    source = client.post(
        f"/api/v1/assets/upload?name={suffix}-source.png&purpose=source",
        content=image_bytes((94, 128, 152)),
        headers={"Content-Type": "image/png"},
    ).json()["data"]["asset"]
    face = client.post(
        f"/api/v1/assets/upload?name={suffix}-face.png&purpose=face_source",
        content=image_bytes((210, 158, 124)),
        headers={"Content-Type": "image/png"},
    ).json()["data"]["face"]
    return client.post(
        "/api/v1/swap-tasks",
        json={
            "source_asset_ids": [source["id"]],
            "face_profile_id": face["id"],
            "output_format": "png",
        },
    ).json()["data"]["tasks"][0]["id"]


def test_cache_key_changes_with_face_profile_crop_and_provenance() -> None:
    source = SimpleNamespace(sha256="source-hash")
    face_asset = SimpleNamespace(sha256="face-hash")
    face = SimpleNamespace(id="face-1", crop={"x": 0.1})
    settings = {"strength": 80, "provenance": {"pipelineVersion": "v1"}}

    baseline = _cache_key(source, face, face_asset, settings, "preview-v3")
    changed_crop = _cache_key(
        source,
        SimpleNamespace(id="face-1", crop={"x": 0.2}),
        face_asset,
        settings,
        "preview-v3",
    )
    changed_profile = _cache_key(
        source,
        SimpleNamespace(id="face-2", crop={"x": 0.1}),
        face_asset,
        settings,
        "preview-v3",
    )
    changed_pipeline = _cache_key(
        source,
        face,
        face_asset,
        {"strength": 80, "provenance": {"pipelineVersion": "v2"}},
        "preview-v3",
    )

    assert len({baseline, changed_crop, changed_profile, changed_pipeline}) == 4


def test_worker_processes_task_and_reuses_cache() -> None:
    with TestClient(app) as client:
        source = client.post(
            "/api/v1/assets/upload?name=worker-source.png&purpose=source",
            content=image_bytes((94, 128, 152)),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["asset"]
        face = client.post(
            "/api/v1/assets/upload?name=worker-face.png&purpose=face_source",
            content=image_bytes((210, 158, 124)),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["face"]
        payload = {
            "source_asset_ids": [source["id"]],
            "face_profile_id": face["id"],
            "strength": 80,
            "blend": 65,
            "output_format": "png",
        }
        first_task = client.post("/api/v1/swap-tasks", json=payload).json()["data"]["tasks"][0]

        assert run_once() == 1
        completed = client.get(f"/api/v1/swap-tasks/{first_task['id']}").json()["data"]

        second_task = client.post("/api/v1/swap-tasks", json=payload).json()["data"]["tasks"][0]
        assert run_once() == 1
        cached = client.get(f"/api/v1/swap-tasks/{second_task['id']}").json()["data"]
        creations = client.get("/api/v1/creations").json()["data"]["items"]

    assert completed["status"] == "completed"
    assert completed["progress"] == 100
    assert completed["result"]["sizeBytes"] > 0
    assert completed["cacheHit"] is False
    assert completed["performance"]["durationMs"] >= 0
    assert completed["performance"]["stages"]
    assert completed["provenance"]["pipelineVersion"] == "image-pipeline-v2"
    assert completed["settings"]["performancePreset"] == "balanced"
    assert completed["settings"]["processMaxSide"] == 2048
    assert completed["settings"]["blendMode"] == "seamless"
    assert completed["settings"]["colorTransfer"] == "lab_stats"
    assert completed["settings"]["restoration"] == "unavailable"
    assert completed["provenance"]["engineVersion"] == "preview-v3"
    assert completed["provenance"]["models"] == []
    assert {item["stage"] for item in completed["performance"]["stages"]} >= {
        "queue",
        "loading_task",
        "persisting",
    }
    cache_trace = next(
        item for item in completed["performance"]["stages"] if item["stage"] == "cache_lookup"
    )
    assert cache_trace["details"]["provider"] == "opencv-cpu"
    assert cache_trace["details"]["sourceWidth"] == 180
    assert cache_trace["details"]["resourcesAtFinish"]["processRssBytes"] > 0
    assert cached["status"] == "completed"
    assert cached["cacheHit"] is True
    assert creations[0]["engineVersion"] == "preview-v3"
    assert creations[0]["provenance"]["pipelineVersion"] == "image-pipeline-v2"
    assert creations[0]["durationMs"] is not None


def test_failed_task_can_be_retried_and_cancelled() -> None:
    with TestClient(app) as client:
        source = client.post(
            "/api/v1/assets/upload?name=missing-source.png&purpose=source",
            content=image_bytes((60, 72, 80)),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["asset"]
        face = client.post(
            "/api/v1/assets/upload?name=retry-face.png&purpose=face_source",
            content=image_bytes((190, 152, 130)),
            headers={"Content-Type": "image/png"},
        ).json()["data"]["face"]
        task = client.post(
            "/api/v1/swap-tasks",
            json={
                "source_asset_ids": [source["id"]],
                "face_profile_id": face["id"],
                "output_format": "png",
            },
        ).json()["data"]["tasks"][0]
        source_path = get_settings().resolved_storage_root / source["mediaUrl"].removeprefix(
            "/media/"
        )
        source_path.unlink()

        assert run_once() == 1
        failed = client.get(f"/api/v1/swap-tasks/{task['id']}").json()["data"]
        retried = client.post(f"/api/v1/swap-tasks/{task['id']}/retry").json()["data"]
        cancelled = client.post(f"/api/v1/swap-tasks/{task['id']}/cancel").json()["data"]

    assert failed["status"] == "failed"
    assert failed["errorCode"] == "processing_failed"
    assert retried["status"] == "queued"
    assert retried["attempt"] == 2
    assert cancelled["status"] == "cancelled"


def test_processing_cancellation_cleans_partial_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    written: list[Path] = []

    def cancelling_engine(
        _source: Path,
        _face: Path,
        output: Path,
        _crop: dict,
        _settings: dict,
        progress,
    ) -> tuple[int, int]:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"partial")
        written.append(output)
        with SessionLocal.begin() as session:
            task = session.get(SwapTask, active_task_id)
            assert task is not None
            task.status = TaskStatus.CANCELLED
            task.stage = "cancelled"
        progress("saving", 90)
        return (1, 1)

    monkeypatch.setattr(worker_main, "resolve_image_engine", lambda *_args: cancelling_engine)
    with TestClient(app) as client:
        active_task_id = submit_image_task(client, "processing-cancel")
        assert worker_main.run_once() == 1
        result = client.get(f"/api/v1/swap-tasks/{active_task_id}").json()["data"]
    with SessionLocal() as session:
        creation = session.scalar(select(Creation).where(Creation.task_id == active_task_id))

    assert result["status"] == "cancelled"
    assert creation is None
    assert written and all(not path.exists() for path in written)


@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (RuntimeError("provider_unavailable"), "provider_unavailable"),
        (MemoryError(), "out_of_memory"),
    ],
)
def test_worker_isolates_provider_and_memory_failures(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    expected_code: str,
) -> None:
    cleared: list[bool] = []

    def failing_engine(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(worker_main, "resolve_image_engine", lambda *_args: failing_engine)
    monkeypatch.setattr(worker_main, "clear_engine_sessions", lambda: cleared.append(True))
    with TestClient(app) as client:
        task_id = submit_image_task(client, expected_code)
        assert worker_main.run_once() == 1
        task = client.get(f"/api/v1/swap-tasks/{task_id}").json()["data"]
        creations = client.get("/api/v1/creations").json()["data"]["items"]

    assert task["status"] == "failed"
    assert task["errorCode"] == expected_code
    assert task["performance"]["stages"][-1]["details"]["errorCode"] == expected_code
    assert creations == []
    assert cleared == [True]


def test_worker_fails_closed_when_resources_are_below_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        worker_main,
        "resource_snapshot",
        lambda: {
            "processRssBytes": 1,
            "systemMemoryAvailableBytes": 0,
            "diskFreeBytes": 0,
        },
    )
    with TestClient(app) as client:
        task_id = submit_image_task(client, "resource-floor")
        assert worker_main.run_once() == 1
        task = client.get(f"/api/v1/swap-tasks/{task_id}").json()["data"]

    assert task["status"] == "failed"
    assert task["errorCode"] == "resource_unavailable"


def test_worker_restart_recovers_once_then_fails_at_attempt_limit() -> None:
    with TestClient(app) as client:
        task_id = submit_image_task(client, "restart")
        assert worker_main.claim_next_task() == task_id
        first = worker_main.recover_interrupted_tasks()
        recovered = client.get(f"/api/v1/swap-tasks/{task_id}").json()["data"]
        assert worker_main.claim_next_task() == task_id
        second = worker_main.recover_interrupted_tasks()
        failed = client.get(f"/api/v1/swap-tasks/{task_id}").json()["data"]

    with SessionLocal() as session:
        traces = session.scalars(
            select(TaskStageTrace)
            .where(TaskStageTrace.task_id == task_id)
            .order_by(TaskStageTrace.attempt)
        ).all()
    assert first == {"recovered": 1, "failed": 0}
    assert recovered["status"] == "queued"
    assert recovered["attempt"] == 2
    assert second == {"recovered": 0, "failed": 1}
    assert failed["status"] == "failed"
    assert failed["errorCode"] == "worker_interrupted"
    assert [(trace.attempt, trace.stage) for trace in traces] == [
        (1, "worker_interrupted"),
        (2, "worker_interrupted"),
    ]


def test_engine_session_cache_reuses_and_releases_detector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[object] = []

    class FakeDetector:
        def __init__(self, _path: Path, **_kwargs):
            created.append(self)

    engine_runtime.clear_engine_sessions()
    monkeypatch.setattr(engine_runtime, "YuNetFaceDetector", FakeDetector)
    first = engine_runtime._detector("model.onnx", "model-sha", True)
    second = engine_runtime._detector("model.onnx", "model-sha", True)
    cached = engine_runtime.engine_session_cache()
    engine_runtime.clear_engine_sessions()
    third = engine_runtime._detector("model.onnx", "model-sha", True)
    engine_runtime.clear_engine_sessions()

    assert first is second
    assert third is not first
    assert len(created) == 2
    assert cached["hits"] == 1
    assert cached["currentSize"] == 1


def test_worker_processes_gif_and_video() -> None:
    gif_output = BytesIO()
    frames = [
        Image.new("RGB", (80, 96), color)
        for color in [(90, 120, 150), (120, 90, 150), (150, 110, 90)]
    ]
    frames[0].save(
        gif_output, format="GIF", save_all=True, append_images=frames[1:], duration=80, loop=0
    )
    with TemporaryDirectory() as temp_value:
        video_path = Path(temp_value) / "tiny.mp4"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x5e8098:s=80x96:d=0.5:r=4",
                "-pix_fmt",
                "yuv420p",
                str(video_path),
            ],
            check=True,
            capture_output=True,
        )
        with TestClient(app) as client:
            face = client.post(
                "/api/v1/assets/upload?name=media-face.png&purpose=face_source",
                content=image_bytes((210, 170, 140)),
                headers={"Content-Type": "image/png"},
            ).json()["data"]["face"]
            gif_asset = client.post(
                "/api/v1/assets/upload?name=motion.gif&purpose=source",
                content=gif_output.getvalue(),
                headers={"Content-Type": "image/gif"},
            ).json()["data"]["asset"]
            video_asset = client.post(
                "/api/v1/assets/upload?name=clip.mp4&purpose=source",
                content=video_path.read_bytes(),
                headers={"Content-Type": "video/mp4"},
            ).json()["data"]["asset"]
            gif_task = client.post(
                "/api/v1/swap-tasks",
                json={
                    "source_asset_ids": [gif_asset["id"]],
                    "face_profile_id": face["id"],
                    "output_format": "gif",
                },
            ).json()["data"]["tasks"][0]
            video_task = client.post(
                "/api/v1/swap-tasks",
                json={
                    "source_asset_ids": [video_asset["id"]],
                    "face_profile_id": face["id"],
                    "output_format": "mp4",
                },
            ).json()["data"]["tasks"][0]
            assert run_once() == 1
            assert run_once() == 1
            gif_result = client.get(f"/api/v1/swap-tasks/{gif_task['id']}").json()["data"]
            video_result = client.get(f"/api/v1/swap-tasks/{video_task['id']}").json()["data"]

    assert gif_result["status"] == "completed"
    assert gif_result["result"]["mimeType"] == "image/gif"
    assert video_result["status"] == "completed"
    assert video_result["result"]["mimeType"] == "video/mp4"


def test_gif_engine_preserves_distinct_frames_durations_and_loop(tmp_path: Path) -> None:
    source = tmp_path / "source.gif"
    face = tmp_path / "face.png"
    output = tmp_path / "output.gif"
    frames = [Image.new("RGB", (24, 24), color) for color in ("red", "green", "blue")]
    frames[0].save(
        source,
        save_all=True,
        append_images=frames[1:],
        duration=[40, 80, 120],
        loop=2,
    )
    Image.new("RGB", (24, 24), "white").save(face)

    def copy_engine(source_path, _face, output_path, _crop, _settings, _progress):
        Image.open(source_path).convert("RGB").save(output_path)
        return (24, 24)

    run_gif_engine(source, face, output, {}, {}, lambda *_: None, copy_engine)
    with Image.open(output) as animation:
        durations = []
        for index in range(animation.n_frames):
            animation.seek(index)
            durations.append(animation.info["duration"])
        assert animation.n_frames == 3
        assert durations == [40, 80, 120]
        assert animation.info["loop"] == 2
