# T-042 identity boundaries

`identity.py` defines `Workspace`, `Membership` and owner/editor/viewer
authorization helpers around an opaque account-center subject. These helpers
are not wired into project authorization. The FastAPI service currently uses
the account-center subject, optional allowed-subject list and per-project
owner field; admins may access projects, and an eligible account may claim an
unowned legacy project. `workspaceId` can be stored in the project profile but
does not currently grant workspace membership authorization.

The service does not create accounts or persist credentials. Authentication
is disabled by default in code for local development. The NAS startup script
sets it to enabled and refuses to start if disabled; with authentication on,
`auth.py` validates the account-center session and only the exact `/healthz`
path is public. Write requests also require a same-origin `Origin` header.
Whether a running deployment uses this script/configuration must be verified
from that environment.
