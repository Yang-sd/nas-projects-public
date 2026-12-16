# T-144 immutable dataset versions

`DatasetVersionStore.freeze()` validates samples, snapshots their IDs and
creates deterministic train/validation partitions from an explicit seed. The
snapshot carries a revision hash and cannot be overwritten under the same
version ID. A separate deletion map records rights withdrawal or cleanup reason
and an optional replacement sample without changing the frozen ID lists.

This node does not approve training rights, rewrite source files or remove
bytes. Training eligibility must still pass the DatasetSample review and usage
gates.
