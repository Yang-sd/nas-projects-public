# Threat Model

## Assets And Boundaries

The protected assets are Provider credentials, Hub/Agent tokens, NAS data,
submitted documents, model outputs, task history, and email commands. The
boundaries are client to Gateway, Gateway to Worker, Worker to CC Switch,
Worker to internet, Worker to Ollama, and NAS host maintenance scripts.

```text
trusted client -> token gateway -> Worker -> CC Switch -> Provider
                                  -> Ollama
                                  -> agent egress (agent_task only)
email inbox -> allowlisted intake -> analysis job only
NAS scheduler -> backup/monitor -> DSM native notification mail
```

## Main Threats And Controls

| Threat | Control |
| --- | --- |
| Spoofed client | 32-byte service token, constant-time comparison, client ID audit |
| Agent privilege escalation | Separate Agent token; root-owned secrets; Worker drops to UID 10001 before jobs; ordinary and email jobs cannot select full access |
| Prompt injection | Server-owned templates, untrusted-data delimiters, read-only analysis sandbox |
| Host/NAS compromise | Non-root Worker, no Docker socket, no host root/home/share mounts, dropped capabilities |
| Provider key disclosure | Key only in CC Switch secret; Worker receives a non-secret placeholder |
| SSRF and exfiltration | Analysis tasks have no command network; Agent egress is explicit and audited |
| Path traversal | Relative allowlisted input paths, symlink rejection, authenticated artifact path checks |
| Queue denial of service | Single complex worker, queue limit, request limits, timeout, cancellation, token budgets |
| Duplicate side effects | Idempotency keys; automatic job retries exclude `agent_task` |
| Supply-chain replacement | Pinned CC Switch/Codex versions and checksum verification |
| Email spoofing | TLS IMAP, exact sender allowlist, subject prefix, UID checkpoint, no Agent token |
| Backup leakage | Standard backup excludes secrets and CC Switch credential state |

## Accepted MVP Residual Risk

`agent_task` is an administrator capability, not a tenant sandbox. After both
tokens are verified, Codex runs as the non-root Worker UID with
`danger-full-access` inside the Worker container. It cannot read root-owned Hub
secrets, the Provider key, Docker socket, NAS host, home directories, or
unrelated shares, but it can access the Hub's mounted Worker data volume.

This is accepted only while the service is single-user, internal, and the
Agent token is held by trusted administration clients. Email intake and normal
applications never receive that token. Before accounts, untrusted Agent
prompts, or multi-tenant data are introduced, move privileged execution to a
separate per-task runner that does not mount the API database or other jobs.

## Emergency Response

1. Disable the Gateway or remove the affected client from `nas-ai-client-access`.
2. Rotate the service token, Agent token, or Provider key independently.
3. Recreate only the service that consumes the rotated secret.
4. Scan Worker/CC Switch logs and SQLite events for request and job IDs.
5. Run the security tests and an isolated restore verification before reopening.
