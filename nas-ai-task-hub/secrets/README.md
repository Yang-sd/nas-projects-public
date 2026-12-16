# Secrets

Create these two files before starting the production Compose stack:

- `ai_hub_token`: a random service token containing at least 24 characters.
- `provider_api_key`: the upstream model provider API key used only by CC Switch.

On the NAS, assign `ai_hub_token` to UID/GID `10001` and
`provider_api_key` to UID/GID `10002`, then set both files to mode `0400`.
They are intentionally excluded from Git.
