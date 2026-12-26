"""Evaluation agent. The gate a correction must pass before it can enter the production index.

Gate: the candidate passage must rank in the top `top_k` for the question that produced the case, when
compared with the other active passages of the same product, AND reach `min_score` (the low-confidence bar),
so that a passage which shares only the product name cannot pass. The candidate replaces its own
previous version in the comparison. Vectors are unit-normalised, so cosine similarity is a dot product.
"""

from __future__ import annotations

import hashlib


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def run_gate(
    question_vector: list[float],
    candidate_key: str,
    candidate_vectors: list[list[float]],
    others: list[tuple[str, list[float]]],
    *,
    top_k: int = 3,
    min_score: float = 0.22,
) -> dict:
    scores: dict[str, float] = {}
    for key, vector in others:
        scores[key] = max(scores.get(key, -1.0), _dot(question_vector, vector))
    scores[candidate_key] = max(_dot(question_vector, v) for v in candidate_vectors)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    rank = [key for key, _ in ranked].index(candidate_key) + 1
    return {
        "passed": rank <= top_k and scores[candidate_key] >= min_score,
        "min_score": min_score,
        "rank": rank,
        "top_k": top_k,
        "candidate_score": round(scores[candidate_key], 4),
        "ranking": [key for key, _ in ranked[:top_k + 1]],
    }


def evaluation_ref(change_id: str, result: dict) -> str:
    digest = hashlib.sha256(repr(sorted(result.items())).encode("utf-8")).hexdigest()[:8]
    return f"EVAL-{change_id}-{digest}"
