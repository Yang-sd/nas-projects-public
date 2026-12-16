# T-085 image edit task structures

Date: 2026-08-22

`image_tasks.py` defines Artifact-backed references, MaskEditRequest and
ImageToImageRequest with optional multi-reference inputs. Validation limits
prompt/source/mask presence, mask feather, denoise and reference count before a
worker can access bytes.
