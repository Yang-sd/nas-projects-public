# T-070 model management console contract

Date: 2026-08-22

`frontend/src/model-api.ts` provides typed model listing, lifecycle action and
manifest verification calls. It encodes the backend response and surfaces HTTP
errors rather than inventing status. A future UI can bind these functions to
the Models route; download/verify buttons must remain disabled until the backend
exposes an authorized operation and LicenseGate allows it.
