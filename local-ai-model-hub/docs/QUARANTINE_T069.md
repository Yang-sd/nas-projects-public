# T-069 corrupt weight quarantine and cleanup

Date: 2026-08-22

`verify_sha256` checks a weight file before activation. `quarantine_file` moves a
bad file under an operator-approved quarantine root and writes a reason sidecar;
`secure_cleanup` refuses to delete the root itself or anything outside it.

The functions are filesystem primitives only. They do not fetch weights or
decide license approval.
