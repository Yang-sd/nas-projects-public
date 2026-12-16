# T-030 model decisions, risks and quarterly review

Date: 2026-08-22

`data/model-governance-v1.json` is the current decision record. It explicitly
states that no production default is selected because licenses, pinned weight
evidence and target-device benchmarks are incomplete.

The risk register tracks license uncertainty, missing weight integrity, quality
and hardware measurements, and voice/training rights. Every risk is currently
open with a concrete mitigation. The quarterly review checks source versions,
license/use terms, hashes, quality, hardware, security incidents and rollback;
it requires reviewer, timestamp, decision diff, benchmark and risk-change
evidence.
