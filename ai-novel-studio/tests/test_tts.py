import tempfile
import unittest
from pathlib import Path
import sys
from uuid import uuid4


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ai_novel_studio.tts import DEFAULT_VOICE, VOICE_PRESETS, TTSJobManager
from ai_novel_studio.tts_urls import with_tts_urls


class TTSJobManagerTest(unittest.TestCase):
    def test_tts_urls_are_added_without_mutating_the_stored_job(self):
        job = {
            "id": "job-1",
            "projectId": "project-1",
            "chapterId": "chapter-1",
            "manifest": {
                "segments": [
                    {"index": 2, "filename": "segment.wav", "text": "正文"},
                    None,
                ]
            },
        }

        result = with_tts_urls(job)

        self.assertEqual(
            result["manifest"]["segments"],
            [{
                "index": 2,
                "text": "正文",
                "audioUrl": "/v1/projects/project-1/chapters/chapter-1/tts/jobs/job-1/audio/2",
            }],
        )
        self.assertEqual(job["manifest"]["segments"][0]["filename"], "segment.wav")

    def test_voice_presets_have_a_stable_narration_default(self):
        self.assertEqual(DEFAULT_VOICE, "中文女声（Qwen3-TTS·Serena）")
        self.assertEqual(VOICE_PRESETS[DEFAULT_VOICE]["engine"], "qwen3-tts")
        self.assertEqual(VOICE_PRESETS[DEFAULT_VOICE]["speaker"], "serena")

    def test_split_segments_keeps_content_in_readable_chunks(self):
        text = "第一段。\n\n第二段，" + ("连续内容。" * 100)
        segments = TTSJobManager._split_segments(text)

        self.assertEqual("".join(segments).replace(" ", ""), text.replace("\n\n", "").replace(" ", ""))
        self.assertTrue(all(len(segment) <= TTSJobManager.MAX_SEGMENT_LENGTH for segment in segments))

    def test_completed_job_and_audio_are_restored_by_safe_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = TTSJobManager(
                output_root=root / "outputs",
                artifact_root=root / "artifacts",
            )
            job_id = str(uuid4())
            job_dir = root / "artifacts" / job_id
            job_dir.mkdir(parents=True)
            audio = job_dir / "segment-0000.wav"
            audio.write_bytes(b"RIFF test audio")
            job = {
                "id": job_id,
                "projectId": "project-1",
                "chapterId": "chapter-1",
                "status": "completed",
                "sourceRevision": 3,
                "createdAt": 1,
                "manifest": {
                    "segments": [{"index": 0, "text": "一段正文", "filename": audio.name}],
                },
            }
            manager.jobs[job_id] = job
            manager._persist_job(job_id)

            restored = TTSJobManager(
                output_root=root / "outputs",
                artifact_root=root / "artifacts",
            )
            result = restored.get("project-1", "chapter-1", job_id)
            self.assertIsNotNone(result)
            self.assertEqual(result["sourceRevision"], 3)
            self.assertEqual(restored.audio_path("project-1", "chapter-1", job_id, 0), audio.resolve())
            self.assertIsNone(restored.audio_path("project-1", "chapter-1", "../escape", 0))


if __name__ == "__main__":
    unittest.main()
