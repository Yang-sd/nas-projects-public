# T-028 license blocklist

Date: 2026-08-22

`data/license-blocklist-v1.json` is generated from the evidence and usage
review indexes. `LicenseGate` is the executable check used before a future model
download or formal registration: unknown candidate IDs and records whose
decision is not `allowed` raise `LicenseBlocked`.

The current blocklist contains all 15 candidates with `decision=blocked`, because
none has complete weight-license, usage-permission and pinned-weight evidence.
The default decision is fail-closed; adding a model to a candidate catalog does
not make it downloadable.
