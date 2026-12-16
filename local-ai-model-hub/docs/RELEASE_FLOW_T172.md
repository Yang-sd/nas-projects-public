# T-172 release lifecycle flow

`LifecycleFlow` records the guarded path from license approval to model
download, hash verification, load, completed Job, saved result, LoRA approval
and deletion. Each transition requires its predecessor; deletion is blocked by
active references. This acceptance primitive does not execute a download or
claim that any unreviewed model is available.
