import unittest

from local_ai_model_hub.image_params import ImageGenerationParameters, ImageParameterError, validate_image_parameters


class ImageParamsTest(unittest.TestCase):
    def test_valid_parameters_and_rejections(self):
        self.assertEqual(validate_image_parameters(ImageGenerationParameters()).width, 1024)
        with self.assertRaisesRegex(ImageParameterError, "pixels_exceeded"):
            validate_image_parameters(ImageGenerationParameters(4096, 4096))
        with self.assertRaisesRegex(ImageParameterError, "seed_invalid"):
            validate_image_parameters(ImageGenerationParameters(seed=-1))


if __name__ == "__main__":
    unittest.main()
