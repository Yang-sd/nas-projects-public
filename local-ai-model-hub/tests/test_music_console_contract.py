import unittest
from pathlib import Path


SOURCE = Path(__file__).parents[1] / "frontend" / "src" / "music-api.ts"


class MusicConsoleContractTest(unittest.TestCase):
    def test_music_run_projection_contains_audio_waveform_and_comparison(self):
        source = SOURCE.read_text(encoding="utf-8")
        for marker in ("MusicRun", "compareMusicRuns", "audioSource", "waveformArtifact", "sampleRate"):
            self.assertIn(marker, source)
        self.assertIn("?? null", source)


if __name__ == "__main__":
    unittest.main()
