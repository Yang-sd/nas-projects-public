# NAS domain deployment

Public hostname: `https://faceswap.example.com`. The Cloudflare Tunnel origin is
`http://127.0.0.1:8192` on the NAS.

The NAS appuserment runs the frontend and API with an isolated SQLite database and media bind
mount. It does not run the high-quality inference Worker. The M1 or a future licensed GPU Worker
remains the intended inference host; an offline Worker must be shown truthfully in the UI.

The public hostname is protected by the shared Gantt account center. Nginx validates the
cross-subdomain HttpOnly `exampleuser_session` cookie against Gantt and redirects unauthenticated
browser requests to `https://gantt.example.com/sso/login`; only `/healthz` is anonymous.
The old per-project `.htpasswd` mount is no longer used.

Deploy from `/var/services/homes/appuser/project/ai-face-swap-studio` with:

```bash
sudo /usr/local/bin/docker-compose -f deploy/compose.nas.yml up -d --build
curl -fsS http://127.0.0.1:8192/healthz
```

Rollback keeps `storage` intact: stop the new compose stack and start the previously tagged images.
Back up the complete `storage` directory before any schema-changing release. Never include `.env`,
`secrets`, uploads, face profiles, creations, database files or model weights in source sync.
