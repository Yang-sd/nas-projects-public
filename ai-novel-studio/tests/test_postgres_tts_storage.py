import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio.postgres_tts_storage import PostgresTTSStorage  # noqa: E402


class MemoryPostgres:
    def __init__(self):
        self.jobs = {}
        self.segments = {}

    def connect(self, _dsn):
        return MemoryConnection(self)


class MemoryConnection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return MemoryCursor(self.database)


class MemoryCursor:
    def __init__(self, database):
        self.database = database
        self.row = None
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, query, params=None):
        params = params or ()
        if query.startswith("INSERT INTO") and '"tts_jobs"' in query:
            job_id, project_id, chapter_id, document, created_at = params
            decoded = json.loads(document)
            self.database.jobs[job_id] = {
                "project_id": project_id,
                "chapter_id": chapter_id,
                "document": decoded,
                "created_at": created_at,
            }
        elif query.startswith("SELECT document") and "WHERE project_id" in query:
            self.rows = [
                (record["document"],)
                for record in self.database.jobs.values()
                if record["project_id"] == params[0]
                and record["chapter_id"] == params[1]
            ]
        elif query.startswith("SELECT document") and '"tts_jobs"' in query:
            current = self.database.jobs.get(params[0])
            self.row = (current["document"],) if current else None
        elif query.startswith("INSERT INTO") and '"tts_segments"' in query:
            job_id, index, audio = params
            self.database.segments[(job_id, index)] = bytes(audio)
        elif query.startswith("SELECT audio_wav"):
            audio = self.database.segments.get((params[0], params[1]))
            self.row = (audio,) if audio is not None else None
        elif query.startswith("SELECT segment_index, audio_wav"):
            self.rows = [
                (index, audio)
                for (job_id, index), audio in self.database.segments.items()
                if job_id == params[0]
            ]

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class PostgresTTSStorageTest(unittest.TestCase):
    def setUp(self):
        self.database = MemoryPostgres()
        self.storage = PostgresTTSStorage(
            "postgresql+psycopg://user:password@localhost/db",
            connection_factory=self.database.connect,
        )
        self.job = {
            "id": "12345678-1234-1234-1234-123456789abc",
            "projectId": "project-1",
            "chapterId": "chapter-1",
            "status": "completed",
            "createdAt": 1,
            "manifest": {
                "segments": [{"index": 0, "filename": "segment-0000.wav"}],
            },
        }
        self.audio = b"RIFF" + b"0" * 48

    def test_job_and_segment_round_trip(self):
        self.storage.save_job(self.job)
        self.storage.save_segment(self.job["id"], 0, self.audio)

        self.assertEqual(self.storage.load_job(self.job["id"]), self.job)
        self.assertEqual(self.storage.list_jobs("project-1", "chapter-1"), [self.job])
        self.assertEqual(self.storage.load_segment(self.job["id"], 0), self.audio)

    def test_import_is_idempotent_and_refuses_conflicts_without_deleting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job_dir = root / self.job["id"]
            job_dir.mkdir()
            (job_dir / "job.json").write_text(json.dumps(self.job), encoding="utf-8")
            (job_dir / "segment-0000.wav").write_bytes(self.audio)

            self.assertEqual(self.storage.import_filesystem(root), (1, 1))
            self.assertEqual(self.storage.import_filesystem(root), (0, 0))
            self.assertTrue((job_dir / "job.json").is_file())
            self.assertTrue((job_dir / "segment-0000.wav").is_file())

            altered = dict(self.job, message="different")
            self.database.jobs[self.job["id"]]["document"] = altered
            with self.assertRaisesRegex(ValueError, "job_conflict"):
                self.storage.import_filesystem(root)


if __name__ == "__main__":
    unittest.main()
