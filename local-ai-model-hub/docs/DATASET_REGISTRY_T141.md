# T-141 dataset registry

`DatasetRegistry` stores immutable-version identifiers and sample-level
provenance: source URI, creator, rights holder, license, permitted uses,
commercial/derivative flags, UTC acquisition time, byte length and SHA-256.
Samples default to `reviewStatus=pending`; a source or license string alone does
not grant training or redistribution rights.

Dataset versions and samples are owner-scoped. Cross-application reads and
writes fail closed. Approval/rejection workflows, format validation and deletion
maps are intentionally separate T-142 to T-144 nodes.
