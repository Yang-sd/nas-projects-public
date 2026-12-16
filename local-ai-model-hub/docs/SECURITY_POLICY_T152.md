# T-152 proxy and admin security policy

`SecurityPolicy` requires certificate and key paths in production, accepts only
explicit HTTPS origins, and can require a six-digit TOTP code for admin actions.
`verify_totp()` implements the standard 30-second HMAC-SHA1 format with a small
clock-skew window. Secrets are runtime configuration only and never returned by
the policy or committed to `.env.example`.

This node supplies policy checks; it does not claim that a production TLS
reverse proxy or real admin account has been deployed.
