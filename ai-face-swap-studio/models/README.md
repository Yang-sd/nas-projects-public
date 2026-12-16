# Model manifest

`manifest.json` records model provenance, license, expected size and SHA-256. Model binaries are
installed under `storage/data/models` and are intentionally excluded from Git and Docker images.

List and verify models:

```bash
python scripts/model_manager.py list
python scripts/model_manager.py verify yunet-2023mar
```

Install the permissively licensed YuNet detector from its recorded upstream URL:

```bash
python scripts/model_manager.py install yunet-2023mar
```

Install a previously downloaded file without network access, or restore the verified backup kept
by the latest replacement:

```bash
python scripts/model_manager.py install-file yunet-2023mar /path/to/model.onnx
python scripts/model_manager.py rollback yunet-2023mar
```

Online and offline installs check available disk space, write through a `.part` file, verify size
and SHA-256 before replacement, and restore the prior file if final verification fails. The model
backup is operational only; user-media backups remain a separate storage concern.

Restricted or authorization-required weights must not be added with a public download URL. They
require a separate license record and explicit local acknowledgement before registration.
