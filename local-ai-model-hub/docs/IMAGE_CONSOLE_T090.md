# T-090 image model test bench contract

Date: 2026-08-22

`frontend/src/image-api.ts` defines typed preview/quality presets and a result
comparison projection. A future console can dispatch through the real Job API
and compare only returned model IDs/status/artifact references; no fixture output
is embedded.
