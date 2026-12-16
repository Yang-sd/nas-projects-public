# T-132 storage directory conventions

`src/local_ai_model_hub/storage_paths.py` is the single relative-key builder for
uploads, temporary job files, results, thumbnails, training samples and model
weights. It never returns a filesystem root or public URL. Callers select the
configured hot or cold root only after authorization and quota checks.

| Type | Relative key shape | Retention boundary |
| --- | --- | --- |
| upload | `artifacts/{owner}/{sha256[0:2]}/{sha256}/uploads/{artifactId}` | application artifact policy |
| result | `artifacts/{owner}/{sha256[0:2]}/{sha256}/results/{artifactId}` | job/application retention |
| thumbnail | `artifacts/{owner}/{sha256[0:2]}/{sha256}/thumbnails/{artifactId}` | follows source artifact |
| temporary | `tmp/{jobId}/{randomId}` | never backed up; cleanup after terminal job |
| training | `datasets/{owner}/{datasetVersionId}/{sha256}/training/{filename}` | dataset retention |
| model | `models/{modelVersionId}/{sha256}/{filename}` | until model version deletion |

All components are bounded allowlisted identifiers. Hashes must be lowercase
64-character SHA-256 values. Absolute paths, backslashes, empty components and
`..` traversal are rejected. Roots remain deployment configuration and are never
serialized into API responses.

Verification: `PYTHONPATH=src python3 -m unittest tests.test_storage_paths_t132`
and the full project suite; NAS must repeat both before the Ideas node is marked
completed. No model weights or credentials are required by this node.
