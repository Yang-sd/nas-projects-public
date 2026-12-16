import unittest

from local_ai_model_hub.music_tasks import AudioReference, MusicTask, MusicTaskError, validate_music_task


class MusicTasksTest(unittest.TestCase):
    def test_task_types_and_reference_requirements(self):
        validate_music_task(MusicTask("instrumental"))
        validate_music_task(MusicTask("full_song", lyrics="la"))
        validate_music_task(MusicTask("continue", reference=AudioReference("a1", 30)))
        with self.assertRaisesRegex(MusicTaskError, "lyrics_required"):
            validate_music_task(MusicTask("full_song"))
        with self.assertRaisesRegex(MusicTaskError, "reference_audio_required"):
            validate_music_task(MusicTask("variant"))


if __name__ == "__main__":
    unittest.main()
