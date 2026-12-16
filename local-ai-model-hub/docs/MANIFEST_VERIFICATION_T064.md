# T-064 manifest, hash and signature verification

Date: 2026-08-22

`verify_manifest_files` validates every manifest file's safe path, byte length
and SHA-256. `verify_manifest_signature` accepts an injected trusted verifier;
active manifests fail closed when no verifier or a false result is supplied.

The current blocked example has no files and no signature. A future downloader
must verify this result before activation and preserve the checked evidence.
