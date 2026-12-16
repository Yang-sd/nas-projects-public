# T-059 local startup modes

Date: 2026-08-22

`deploy/compose.yaml` and `deploy/Dockerfile` provide a localhost-bound
container path with a healthcheck and a bind-mounted `data` directory.
`deploy/run-mac.sh` starts the zero-dependency Python server natively using the
same environment variables. Neither script uploads credentials or changes NAS
services; copy `deploy/.env.example` to a local chmod-600 `.env` first.
