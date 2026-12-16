# T-087 image artifact and generation log records

Date: 2026-08-22

`ArtifactRecord` distinguishes preview/original/waveform/metadata/log kinds and
requires owner, Job, MIME, byte length, SHA-256 and a safe storage key.
`GenerationLog` appends phase/payload events without exposing storage roots.

This is metadata/audit structure; byte persistence and image generation remain
provider/storage nodes.
