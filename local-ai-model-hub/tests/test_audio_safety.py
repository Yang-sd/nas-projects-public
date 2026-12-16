import tempfile
import unittest
import wave
from pathlib import Path

from local_ai_model_hub.audio_safety import AudioSafetyError, inspect_wav


class AudioSafetyTest(unittest.TestCase):
    def test_wav_metadata_and_corrupt_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            with wave.open(str(path), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(8000)
                stream.writeframes(b"\0\0" * 800)
            info = inspect_wav(path)
            self.assertEqual((info.channels, info.sample_rate), (1, 8000))
            bad = Path(directory) / "bad.wav"
            bad.write_bytes(b"bad")
            with self.assertRaisesRegex(AudioSafetyError, "decode_failed"):
                inspect_wav(bad)


if __name__ == "__main__":
    unittest.main()
