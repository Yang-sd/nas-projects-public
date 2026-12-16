# T-126 TypeScript SDK

Date: 2026-08-22

`sdk/typescript/index.ts` defines dispatch/job types, retry-on-5xx, cancellation,
AbortSignal support, upload helper and `HubError` code/trace propagation. The
SDK does not retry 4xx policy/quota errors.

Package installation and compiled SDK publishing remain later release gates.
