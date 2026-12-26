"""Recurrence agent. Finds duplicate cases (the same normalized question on the same product) in a window.

A duplicate points at the earliest matching case. A high duplicate rate after a correction is the
signal of a recurring answer defect, which is measured in the metrics endpoint.
"""

from __future__ import annotations

from datetime import datetime, timedelta


def find_duplicate(normalized_key: str, product: str, prior_cases: list[dict], *,
                   now: datetime, window_days: int) -> str | None:
    horizon = now - timedelta(days=window_days)
    matches = [
        c for c in prior_cases
        if c["normalized_key"] == normalized_key and c["product"] == product and c["created_at"] >= horizon
    ]
    if not matches:
        return None
    return min(matches, key=lambda c: (c["created_at"], c["case_id"]))["case_id"]


def recurrence_rate(total_cases: int, duplicate_cases: int) -> float:
    return round(duplicate_cases / total_cases, 4) if total_cases else 0.0
