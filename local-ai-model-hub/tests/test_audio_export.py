import unittest

from local_ai_model_hub.audio_export import AudioExportError, AudioExportRequest, validate_audio_export


class AudioExportTest(unittest.TestCase):
    def test_formats_sample_rates_loudness_and_metadata(self):
        self.assertEqual(validate_audio_export(AudioExportRequest("flac")).format, "flac")
        with self.assertRaisesRegex(AudioExportError, "format_invalid"):
            validate_audio_export(AudioExportRequest("ogg"))
        with self.assertRaisesRegex(AudioExportError, "sample_rate"):
            validate_audio_export(AudioExportRequest("wav", sample_rate=123))
        with self.assertRaisesRegex(AudioExportError, "loudness"):
            validate_audio_export(AudioExportRequest("mp3", loudness_lufs=1))


if __name__ == "__main__":
    unittest.main()
