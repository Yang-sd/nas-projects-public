# T-097 audio input safety

Date: 2026-08-22

`inspect_wav` validates file existence/size, WAV decoding, mono/stereo channels,
sample rate, frame count and duration (default max 600 seconds). Corrupt,
oversized or compression-bomb-like inputs are rejected before a worker. FLAC/
MP3 inspection remains an optional codec integration.
