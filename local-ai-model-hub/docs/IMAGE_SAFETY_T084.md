# T-084 image decode and metadata safety

Date: 2026-08-22

`image_safety.normalize_image` uses optional Pillow to decode and fully load an
image, rejects missing/corrupt/oversized inputs and returns an RGB image without
copying EXIF metadata. Pillow absence is explicit `ImageSafetyUnavailable`.

The current environment has no Pillow package, so no image decode claim is made.
