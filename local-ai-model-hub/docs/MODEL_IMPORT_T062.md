# T-062 model import sources

Date: 2026-08-22

`src/local_ai_model_hub/import_sources.py` creates a validated import plan for
Hugging Face, ModelScope, official HTTPS URLs and local directories. It rejects
plain HTTP, unknown schemes, missing local directories and relative
destinations. Every plan still requires a LicenseGate decision before any
download/copy is allowed.

This node implements source classification and safe planning only. No network
weights were downloaded, and no ModelScope/Hugging Face credentials are stored.
