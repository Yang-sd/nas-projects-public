# T-102 capability boundaries

Date: 2026-08-22

`data/capability-boundaries-v1.json` distinguishes multimodal understanding,
speech (ASR/TTS task-specific), image generation/editing, music generation,
text generation and embeddings. Router selection uses explicit capability tags;
it never infers generation from a provider name.
