# T-140 backup and restore drills

`BackupManager` creates a relative-key manifest containing Artifact IDs, byte
lengths and SHA-256 values, then copies bytes through an fsynced temporary file
and atomic rename. Source bytes must already match metadata; an existing backup
with a different digest is a conflict. Restore checks backup availability,
capacity and source hash before writing the restore target and rechecks the
restored hash before promotion.

Missing NAS roots, insufficient capacity and corrupted backup files return
stable errors without leaving a target file. The manifest's `encrypted` flag is
false here because encryption remains operator-managed; this node does not
claim a production backup, NAS failover or secret recovery has occurred.
