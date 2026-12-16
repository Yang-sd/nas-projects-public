import io
import unittest
import wave

from local_ai_model_hub.dataset_import import DatasetImportError, validate_sample


class DatasetImportT142Test(unittest.TestCase):
    def test_text_image_and_music_validators(self):
        text = validate_sample("text", b"{\"title\": \"story\"}", "application/json")
        self.assertEqual(text.text_length, 18)
        png = validate_sample("image", b"\x89PNG\r\n\x1a\nrest", "image/png")
        self.assertEqual(png.modality, "image")
        stream = io.BytesIO()
        with wave.open(stream, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(b"\x00\x00" * 8)
        audio = validate_sample("music", stream.getvalue(), "audio/wav")
        self.assertEqual(audio.audio_sample_rate, 8000)

    def test_invalid_encoding_signatures_mime_and_size_fail_closed(self):
        with self.assertRaisesRegex(DatasetImportError, "utf8"):
            validate_sample("text", b"\xff", "text/plain")
        with self.assertRaisesRegex(DatasetImportError, "signature"):
            validate_sample("image", b"not-image", "image/png")
        with self.assertRaisesRegex(DatasetImportError, "wav"):
            validate_sample("music", b"not-wave", "audio/wav")
        with self.assertRaisesRegex(DatasetImportError, "mime"):
            validate_sample("text", b"x", "image/png")
        with self.assertRaisesRegex(DatasetImportError, "large"):
            validate_sample("text", b"x" * 5, "text/plain", max_bytes=4)


if __name__ == "__main__":
    unittest.main()
