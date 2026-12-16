# T-142 dataset import validators

`validate_sample()` validates bytes before a DatasetSample is registered.
Text samples must be UTF-8 and JSON samples must parse; image samples require
an allowed MIME and PNG/JPEG/WebP signature; music samples require WAV metadata
or FLAC/MP3 signatures. All modalities enforce a byte limit and reject empty,
unknown-MIME, NUL-containing, corrupt or mismatched bytes.

The validator intentionally does not claim image dimensions, audio duration,
copyright clearance or training approval without a real decoder and review
record. Those fields remain separate evidence gates.
