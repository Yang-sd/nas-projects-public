# Local AI Model Hub: Product Scope and Governance Baseline

Version: 2026-08-19

## Target users and trust boundary

The first release serves one operator (the owner of the workstation) and the
owner's explicitly configured applications on a trusted home LAN. It is not a
public multi-tenant service. Future household or multi-user support must add a
workspace and application identity layer before exposing the API beyond the
operator's machine.

## Deployment and capacity

| Environment | Role | Network boundary | Initial capacity |
| --- | --- | --- | --- |
| Apple Silicon development workstation | Control plane, local workers, registry and API | localhost by default; trusted LAN only when explicitly configured | one active heavy model; one generation job at a time |
| NAS storage node | Backups, model manifests, datasets and generated artifacts | mounted storage or authenticated share; no primary inference | asynchronous archive and backup only |
| Optional NVIDIA workstation | Future production inference workers | private LAN, authenticated gateway | start with one worker and a bounded queue; size concurrency only after measured VRAM and latency evidence |

The first client is `ai-novel-studio`. The image and audio clients are planned
consumers, but they do not receive implicit access. Every application gets its
own API identity, capability allow-list, timeout and quota before connecting.

## Capability boundary

The hub exposes six explicit capabilities: `text`, `image`, `music`, `speech`,
`multimodal`, and `embedding`. A model may advertise one or more capabilities,
but the router never infers a missing capability from a provider name. Client
business interfaces stay in their own projects; the hub owns model lifecycle,
routing, queue state, resource policy and generation provenance.

## Non-goals for the first release

- no public model marketplace or anonymous user registration;
- no distributed training or multi-host scheduler;
- no automatic download of a model whose code/weight license is unreviewed;
- no promise of simultaneous residency for multiple heavy models on the
  development workstation;
- no cloud request in privacy mode.

## Governance principles and ownership

1. **Local first:** eligible local models are preferred in `auto` mode and are
   mandatory in `privacy` mode.
2. **Cloud optional:** a cloud provider is an explicit model choice, never an
   implicit fallback for a privacy-sensitive request.
3. **Replaceable models:** jobs record the exact model/provider/version so a
   model can be upgraded, disabled or rolled back without changing client data.
4. **Deletable data:** the operator owns prompts, inputs, artifacts and datasets;
   deletion must remove the record and its referenced files according to the
   retention policy before a project is considered deleted.

Ownership is separated by object type: the hub owns model metadata, routing,
job state and audit events; the client owns domain documents and prompts; the
operator owns generated artifacts and datasets and is responsible for the
licenses attached to them. A provider receives only the payload required by an
explicitly selected route.

## MVP completion line

The MVP is complete when the six capability labels are explicit, reviewed models
can be registered and selected, jobs have a durable state contract with
idempotency/retry/cancel semantics, and every result can be traced to the
request and exact model version. Real model downloads, hardware throughput,
provider quality and multi-user authentication are later gates, not implied by
this document.

## Completion evidence

The executable baseline is the `Model`, `Job`, `HubService` and HTTP contract in
`src/local_ai_model_hub`. The routing and lifecycle tests cover license-gated
selection, privacy mode, idempotency, guarded transitions, retry/dead-letter,
timeout sweeping, persistence and deletion ordering. Hardware, provider and
model-quality claims remain open until measured on the target device.
