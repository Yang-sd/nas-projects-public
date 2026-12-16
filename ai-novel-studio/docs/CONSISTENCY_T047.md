# T-047 storage consistency

`consistency.py` compares the project-owned relative key set with objects
returned by any storage adapter and reports missing references, orphans and
orphan bytes. Cleanup is a separate, explicit `confirm=True` operation; a
normal scan is always read-only. The report is deterministic and does not
expose storage roots or credentials.

The current tests use temporary local storage. This helper is not called by
the service and has no API or scheduled production scan. Production use still
requires the owning database/reference exporter and an operator-approved
retention window before deleting anything.
