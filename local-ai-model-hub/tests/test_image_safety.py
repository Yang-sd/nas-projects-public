import tempfile
import unittest
from pathlib import Path

from local_ai_model_hub.image_safety import ImageSafetyError, ImageSafetyUnavailable, normalize_image


class ImageSafetyTest(unittest.TestCase):
    def test_missing_file_is_rejected_and_optional_decoder_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.png"
            with self.assertRaisesRegex(ImageSafetyError, "file_missing"):
                normalize_image(path)
            invalid = Path(directory) / "invalid.png"
            invalid.write_bytes(b"not an image")
            with self.assertRaises((ImageSafetyUnavailable, ImageSafetyError)):
                normalize_image(invalid)


if __name__ == "__main__":
    unittest.main()
