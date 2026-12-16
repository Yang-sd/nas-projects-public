# T-077 Embedding batch and normalization

Date: 2026-08-22

`embedding.py` defines dimension-checked batches, optional L2 normalization and
model-version provenance. Empty/zero vectors and mixed dimensions fail before a
vector can be stored. Provider execution remains a separate runtime adapter.
