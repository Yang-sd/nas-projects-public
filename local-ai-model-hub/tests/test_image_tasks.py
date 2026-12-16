import unittest

from local_ai_model_hub.image_tasks import ImageReference, ImageToImageRequest, ImageTaskError, MaskEditRequest, validate_image_task


class ImageTasksTest(unittest.TestCase):
    def test_mask_and_img2img_requests_validate(self):
        source = ImageReference("source-1")
        validate_image_task(MaskEditRequest(source, ImageReference("mask-1"), "remove object", feather=4))
        validate_image_task(ImageToImageRequest(source, "style", references=(ImageReference("ref-1"),)))
        with self.assertRaisesRegex(ImageTaskError, "reference_count"):
            validate_image_task(ImageToImageRequest(source, "style", references=tuple(ImageReference(str(i)) for i in range(9))))
        with self.assertRaisesRegex(ImageTaskError, "denoise"):
            validate_image_task(ImageToImageRequest(source, "style", denoise=2))


if __name__ == "__main__":
    unittest.main()
