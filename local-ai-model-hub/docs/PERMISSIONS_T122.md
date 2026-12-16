# T-122 capability and operation permissions

Date: 2026-08-22

`PermissionContext` and its guards cover capability allow-lists, optional model
allow-lists and actions such as dataset/LoRA/admin operations. Missing entries
raise `PermissionDenied`; checks are intended before routing, downloads or
mutations.
