# T-121 API key lifecycle

Date: 2026-08-22

`ApiKeyManager` creates random keys, stores only scrypt salt/digest and a safe
prefix, verifies with constant-time comparison, and supports irreversible
revocation and rotation. Plaintext is returned only from create/rotate and is
never reconstructed from a record.
