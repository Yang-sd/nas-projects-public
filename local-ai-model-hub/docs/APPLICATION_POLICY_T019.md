# T-019 application budgets and scheduling policy

Date: 2026-08-22

The versioned application policy is implemented in
`src/local_ai_model_hub/contracts.py`, exported as
`data/application-policy-v1.json`, and available at
`GET /v1/contracts/application-policy`.

An application must have an explicit capability allow-list and may narrow model
IDs and routing modes. Limits cover concurrent jobs, UTC-day jobs, request and
result bytes, retained Artifact bytes, timeout and max attempts. Scheduling
priority is `low`, `normal` or `high`; priority cannot starve another
application, and every over-limit decision is rejected with a stable quota
error and an audit record rather than silently downgraded.

This is the policy contract. API-key identity, counters, fair scheduling and
quota enforcement are subsequent gateway/queue implementation nodes.
