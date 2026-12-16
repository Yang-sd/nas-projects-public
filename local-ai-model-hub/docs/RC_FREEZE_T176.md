# T-176 release-candidate freeze

`RCFrozenManifest` freezes code, schema, image, model-list, license and
evaluation versions with evidence strings and a canonical SHA-256 manifest hash.
Missing or duplicate kind/version entries block the freeze; item digests are
opaque evidence values and must come from the real build/signing pipeline before
release.
