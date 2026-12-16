# T-013 music application task catalog

Date: 2026-08-22

`data/client-task-catalog-music.json` defines five music workflows. Generation
uses the explicit `music` capability and asynchronous Jobs; format conversion
is a client-owned local operation and is not routed to a model.

| Task | Execution | Important inputs | Result contract |
| --- | --- | --- | --- |
| Lyrics to song | async job | lyrics, style, instruments, mood, tempo, duration, language | audio + waveform, loudness, sample rate, provenance |
| Instrumental | async job | style, instruments, mood, tempo, structure, duration | audio + waveform and generation metadata |
| Continuation | async job | reference audio, duration, tempo/key preservation | audio, source hash, duration and provenance |
| Variant | async job | source audio, variation strength, melody policy | audio, source hash and provenance |
| Format export | local synchronous | source artifact, format, sample rate, loudness | downloadable artifact, hash and encoding metadata |

Reference-audio tasks default to local-only routing and validate MIME, byte size,
duration and channel limits before dispatch. Lyrics and voice policies are
explicit: copyrighted lyrics require review, and living-artist/voice imitation
is blocked by default. Generated audio records model version, source hashes,
sample rate and loudness so export or later review cannot detach an artifact
from its inputs.

This inventory is a contract baseline. It does not claim an ACE-Step/provider
runtime, real audio quality, or hardware throughput is already available.
