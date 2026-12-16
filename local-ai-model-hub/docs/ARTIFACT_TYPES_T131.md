# T-131 Artifact metadata

Date: 2026-08-22

`ArtifactMetadata` validates kind (upload/temporary/result/preview/thumbnail/
training/model), MIME, byte length, owner/job/source references and a lowercase
64-character SHA-256. It contains no storage root or public URL.
