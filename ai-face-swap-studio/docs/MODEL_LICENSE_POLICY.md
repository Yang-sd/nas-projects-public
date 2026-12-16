# Model license decision

Decision date: 2026-08-08

## Current use boundary

The project is approved for private, personal and non-commercial local evaluation using media the
operator owns or is authorized to process. A public anonymous high-quality face-swap endpoint is
not approved. Commercial use, redistribution of model weights and multi-user deployment require a
new review.

## Private local release scope

The project is operated in `PRIVATE_LOCAL_MODE=true` by default. Public-release gates such as
multi-user beta, public deployment, human release signature and long-duration operations are
removed from the local completion path. Preview and Landmark engines may be used directly for
personal work. This scope change does not authorize restricted weights, bypass source/media
consent, or turn an experimental engine into a quality guarantee.

## Decisions

| Component | Decision | Reason |
| --- | --- | --- |
| Existing `preview-v3` code | Approved | Project-owned OpenCV/Pillow compositing code. |
| OpenCV Zoo YuNet detector | Approved | Model directory is MIT licensed; source and SHA-256 are pinned in `models/manifest.json`. |
| InsightFace code | Reference/adapter only | Code is MIT, but code and pretrained model licenses are separate. |
| InsightFace pretrained models and `inswapper` | Blocked pending authorization | InsightFace states pretrained models are generally non-commercial research assets and asks users to contact it for `inswapper` licensing. No authorized local weight is present. |
| SimSwap | Blocked from product integration | CC BY-NC 4.0 and large research checkpoints; it may only be reconsidered for a separately documented non-commercial experiment. |
| CodeFormer | Blocked by default | S-Lab License permits non-commercial use; it requires explicit review before local evaluation. |
| GFPGAN | Candidate optional restoration | Code is Apache-2.0, but each weight and dependency still needs provenance and identity-drift testing. |
| FaceFusion | Architecture reference only | OpenRAIL-AS and model-specific obligations make direct bundling a separate decision. |

## Enforcement

- Model binaries live under `storage/data/models`, never in Git or the default Docker image.
- Each installable model requires a manifest entry with upstream URL, license URL, size and SHA-256.
- The model manager only downloads `distribution=permissive` entries by default.
- Restricted weights require a local license record and explicit configuration. A URL copied from a
  third-party file host is not acceptable provenance.
- Model installation checks free space and supports a verified offline file. Replacement keeps one
  local rollback copy; model backups are not mixed with database or user-media backups.
- The API and UI must expose the actual engine and must not label `preview-v3` as neural identity
  swapping or silently downgrade a high-quality request.

## Go/No-Go result

`P-126` is a **Go** for the permissive YuNet landmark-preview path and the engine/model-management
infrastructure. It is a **No-Go** for an `inswapper` or other identity model until an authorized
weight and its permitted use are documented.
