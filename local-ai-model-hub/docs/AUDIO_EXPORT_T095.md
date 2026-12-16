# T-095 audio export contract

Date: 2026-08-22

`AudioExportRequest` validates WAV/FLAC/MP3, supported sample rates, LUFS target
and bounded metadata before an export worker. The conversion engine and codec
quality are separate runtime gates.
