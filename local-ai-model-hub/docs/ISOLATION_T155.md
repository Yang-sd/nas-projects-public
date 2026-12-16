# T-155 resource isolation

`ResourceIsolation` registers owner-scoped Artifact, Dataset and LoRA resources.
Owners can access their resources by default; other applications require an
explicit resource/type/application/action grant. Grants can be revoked, unknown
resources fail closed and ownership conflicts are rejected. Content hashes,
names and model capability do not imply access.
