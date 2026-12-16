# T-143 dataset risk scanning

`DatasetRiskScanner` runs format validation, rights gates, duplicate-hash
detection and lightweight anomaly checks. Text scans detect email, phone and
credit-card-shaped strings but only report a code and count, never the matched
value. A pending review or missing `training` permission is high-risk and
blocked; duplicate hashes are reported without crossing application namespaces.

Corrupt/empty bytes are blocked through the T-142 validator. The scanner is a
preflight signal, not a substitute for human copyright review, PII adjudication
or model-quality evaluation.
