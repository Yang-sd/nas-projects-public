# Unified Auth

Self-hosted Logto deployment for the Synology NAS.

## Endpoints

- User/OIDC endpoint: `http://192.0.2.10:3001`
- Admin Console backend: `http://192.0.2.10:3002`

The initial administrator account has been created. Logto blocks the Admin
Console in an insecure HTTP/IP browser context, so configure its HTTPS reverse
proxy before routine administration.
PostgreSQL data is persisted in the Docker volume `unified-auth_logto-postgres`.

## Synology deployment

The project directory on the NAS is `/volume1/docker/logto`. Manage the stack
as the `unified-auth` project in Container Manager.

Before exposing Logto outside the LAN, configure HTTPS reverse proxies for both
the user endpoint and the Admin Console, then update `LOGTO_ENDPOINT` and
`LOGTO_ADMIN_ENDPOINT` in `.env` to those public URLs.

## Connect another service

Create a separate application in Logto for each service. Configure the
service's callback URL, use the Logto OIDC issuer, and validate access tokens
against Logto's JWKS. Each service must still scope database queries to the
authenticated user's `sub` claim (or the selected organization) so users only
see their own records.

## Upgrade

1. Review the Logto release notes and database migration notes.
2. Update the pinned `svhd/logto` image version in `docker-compose.yml`.
3. Rebuild the project from Synology Container Manager.
