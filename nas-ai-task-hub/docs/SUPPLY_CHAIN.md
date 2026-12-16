# Supply Chain And Rollback

## Pinned Components

| Component | Source | Version | License | Integrity |
| --- | --- | --- | --- | --- |
| CC Switch CLI | `SaladDay/cc-switch-cli` | `5.10.1` | MIT | Linux x64 musl SHA-256 `be6836eb42cf6747b3830b15d87902fc6a1331c35263aa7590ed0a37a4430790` |
| Codex CLI | `@openai/codex` | `0.148.0-alpha.9` | Apache-2.0 | npm SHA-512 `SemrHW/3t1LkZLZbBOuNyhAOngfC7+43ytL3Ic2qnw0I+5MIhpxg7IbamQVUr1oL1TUhssK/XQkw17ZUtYVkWg==` |
| CC Switch base | Docker Hub `alpine` | `3.22` | Alpine licenses | Image digest resolved by Docker build |
| Worker base | Docker Hub `node` | `22-bookworm-slim` | Node and Debian licenses | Image digest resolved by Docker build |

Upstream references:

- <https://github.com/SaladDay/cc-switch-cli>
- <https://github.com/SaladDay/cc-switch-cli/releases/tag/v5.10.1>
- <https://github.com/openai/codex>
- <https://www.npmjs.com/package/@openai/codex/v/0.148.0-alpha.9>

The CC Switch release contains checksums but no separate signature asset. The
archive is downloaded from the tagged GitHub release on a trusted workstation,
verified before transfer, and verified again during the image build. The
archive is ignored by Git because it is a rebuild input, not source code.

## Rebuild The CC Switch Archive

```bash
mkdir -p vendor
gh release download v5.10.1 \
  --repo SaladDay/cc-switch-cli \
  --pattern cc-switch-cli-linux-x64-musl.tar.gz \
  --dir vendor

printf '%s  %s\n' \
  be6836eb42cf6747b3830b15d87902fc6a1331c35263aa7590ed0a37a4430790 \
  vendor/cc-switch-cli-linux-x64-musl.tar.gz | shasum -a 256 -c -
```

The NAS build intentionally uses the local archive because direct NAS access
to GitHub release assets can time out. Alpine, Debian, Docker Hub, and npm must
still be reachable for a clean build.

## Upgrade Procedure

1. Read upstream release notes, license changes, and open security issues.
2. Back up Compose, `.env`, persistent data, and encrypted secrets.
3. Download the candidate asset and verify the official checksum.
4. Record current image IDs and tag each current image with a dated rollback tag.
5. Update only the pinned version and checksum build arguments.
6. Build without replacing running containers, then inspect image versions.
7. Recreate the stack in mock mode and run `sudo ./scripts/smoke-test.sh`.
8. Configure a test Provider and run one direct and one Codex task.
9. Keep rollback images until the new version has run cleanly for seven days.

Example rollback tags:

```bash
STAMP="$(date +%Y%m%d-%H%M%S)"
sudo docker tag nas-ai-task-hub-cc-switch:latest "nas-ai-task-hub-cc-switch:rollback-$STAMP"
sudo docker tag nas-ai-task-hub-worker:latest "nas-ai-task-hub-worker:rollback-$STAMP"
sudo docker tag nas-ai-task-hub-gateway:latest "nas-ai-task-hub-gateway:rollback-$STAMP"
```

## Rollback Procedure

1. Stop new submissions and record any running job ID.
2. Restore the previous `.env` and compatible persistent configuration.
3. Retag the dated rollback images to `latest`.
4. Run `sudo /usr/local/bin/docker compose up -d --no-build --force-recreate`.
5. Verify all health checks and run the mock smoke test.
6. Confirm that SQLite task history is readable before reopening clients.

If a schema migration is introduced in a future release, test database restore
in an isolated directory before upgrading production.
