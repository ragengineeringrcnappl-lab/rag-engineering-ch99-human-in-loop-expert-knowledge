"""Demo identities (login) and the reviewer directory (routing data). Both are SYNTHETIC fixtures.

Identities are read from identities.json and used only to issue demo tokens. Reviewers are seeded
into review.reviewers once (ON CONFLICT DO NOTHING), so later changes made through the API survive restarts.
"""

from __future__ import annotations

import json
from pathlib import Path


def load_identities(path: str) -> dict[str, dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return dict(data["identities"])


def load_reviewers(path: str) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(data["reviewers"])


def seed_reviewers(store, path: str) -> int:
    rows = load_reviewers(path)
    with store.tx() as conn:
        for row in rows:
            store.seed_reviewer(conn, {
                "reviewer_id": row["reviewer_id"],
                "display_name": row["display_name"],
                "roles": row["roles"],
                "expertise": row["expertise"],
                "conflict_products": row["conflict_products"],
                "capacity": row["capacity"],
            })
    return len(rows)
