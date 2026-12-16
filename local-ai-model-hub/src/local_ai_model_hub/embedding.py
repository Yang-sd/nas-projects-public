from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


class EmbeddingError(ValueError):
    pass


class EmbeddingRuntimeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: tuple[tuple[float, ...], ...]
    dimension: int
    normalized: bool
    model_version_id: str


def normalize_vector(vector: Sequence[float]) -> tuple[float, ...]:
    values = tuple(float(value) for value in vector)
    norm = math.sqrt(sum(value * value for value in values))
    if not values or norm == 0:
        raise EmbeddingError("embedding_vector_zero_or_empty")
    return tuple(value / norm for value in values)


def build_batch(vectors: Sequence[Sequence[float]], model_version_id: str, *, normalize: bool = True) -> EmbeddingBatch:
    if not vectors or not model_version_id.strip():
        raise EmbeddingError("embedding_batch_required")
    dimension = len(vectors[0])
    if any(len(vector) != dimension for vector in vectors):
        raise EmbeddingError("embedding_dimension_mismatch")
    values = tuple(normalize_vector(vector) if normalize else tuple(float(value) for value in vector) for vector in vectors)
    return EmbeddingBatch(values, dimension, normalize, model_version_id)
