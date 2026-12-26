"""SQL access for the knowledge base, reviewers, cases, decisions, changes and metrics.

Reads use the pool directly. Writes that must be atomic take a connection from `Store.tx()`, so a
decision, its case update and its publication change are committed together or not at all.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from psycopg.types.json import Jsonb

from app.errors import GovernanceError


def _parse_vector(text: str | None) -> list[float]:
    return json.loads(text) if text else []


def _iso(row: dict, *keys: str) -> dict:
    for key in keys:
        if row.get(key) is not None and hasattr(row[key], "isoformat"):
            row[key] = row[key].isoformat()
    return row


class Store:
    def __init__(self, pool):
        self.pool = pool

    @contextmanager
    def tx(self):
        with self.pool.connection() as conn:
            with conn.transaction():
                yield conn

    # ---------------- knowledge base ----------------
    def search(self, literal: str, product: str | None, top_k: int) -> list[dict]:
        sql = """SELECT passage_key, version, chunk_index, product, topic, claim_value, heading, content,
                        source_doc, source_owner, origin, change_id, index_version,
                        1 - (embedding <=> %s::vector) AS score
                 FROM kb.passages
                 WHERE status = 'active' AND (%s::text IS NULL OR product = %s::text)
                 ORDER BY embedding <=> %s::vector
                 LIMIT %s"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, (literal, product, product, literal, top_k)).fetchall()
        for row in rows:
            row["score"] = float(row["score"])
        return rows

    def active_chunks(self, passage_key: str, conn=None) -> list[dict]:
        sql = """SELECT * FROM kb.passages WHERE passage_key = %s AND status = 'active'
                 ORDER BY chunk_index"""
        if conn is not None:
            return conn.execute(sql + " FOR UPDATE", (passage_key,)).fetchall()
        with self.pool.connection() as own:
            return own.execute(sql, (passage_key,)).fetchall()

    def active_for_product(self, product: str, exclude_key: str | None = None) -> list[dict]:
        sql = """SELECT passage_key, embedding::text AS vec FROM kb.passages
                 WHERE status = 'active' AND product = %s AND (%s::text IS NULL OR passage_key <> %s::text)"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, (product, exclude_key, exclude_key)).fetchall()
        return [{"passage_key": r["passage_key"], "vector": _parse_vector(r["vec"])} for r in rows]

    def passages(self, product: str | None = None, status: str | None = None) -> list[dict]:
        sql = """SELECT id, passage_key, version, chunk_index, product, topic, claim_value, heading, content,
                        source_doc, source_owner, origin, status, change_id, index_version, created_at
                 FROM kb.passages
                 WHERE (%s::text IS NULL OR product = %s::text) AND (%s::text IS NULL OR status = %s::text)
                 ORDER BY product, passage_key, version, chunk_index"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, (product, product, status, status)).fetchall()
        return [_iso(r, "created_at") for r in rows]

    def insert_chunks(self, conn, rows: list[dict]) -> None:
        for row in rows:
            conn.execute(
                """INSERT INTO kb.passages (passage_key, version, chunk_index, product, topic, claim_value, heading,
                       content, source_doc, source_owner, origin, status, change_id, index_version,
                       embedding_model, content_sha256, embedding)
                   VALUES (%(passage_key)s, %(version)s, %(chunk_index)s, %(product)s, %(topic)s, %(claim_value)s,
                       %(heading)s, %(content)s, %(source_doc)s, %(source_owner)s, %(origin)s, %(status)s,
                       %(change_id)s, %(index_version)s, %(embedding_model)s, %(content_sha256)s,
                       %(embedding)s::vector)""",
                row,
            )

    def set_chunk_status(self, conn, passage_key: str, version: int, status: str) -> int:
        cur = conn.execute(
            "UPDATE kb.passages SET status = %s WHERE passage_key = %s AND version = %s",
            (status, passage_key, version),
        )
        return cur.rowcount

    def set_active_status(self, conn, passage_key: str, status_from: str, status_to: str) -> int:
        cur = conn.execute(
            "UPDATE kb.passages SET status = %s WHERE passage_key = %s AND status = %s",
            (status_to, passage_key, status_from),
        )
        return cur.rowcount

    def max_version(self, passage_key: str, conn=None) -> int:
        sql = "SELECT COALESCE(MAX(version), 0) AS v FROM kb.passages WHERE passage_key = %s"
        if conn is not None:
            return conn.execute(sql, (passage_key,)).fetchone()["v"]
        with self.pool.connection() as own:
            return own.execute(sql, (passage_key,)).fetchone()["v"]

    def version_rows(self, conn, passage_key: str, version: int) -> list[dict]:
        return conn.execute(
            "SELECT * FROM kb.passages WHERE passage_key = %s AND version = %s ORDER BY chunk_index FOR UPDATE",
            (passage_key, version),
        ).fetchall()

    def reindex_chunk(self, conn, row_id: int, literal: str, index_version: int, model: str) -> None:
        conn.execute(
            "UPDATE kb.passages SET embedding = %s::vector, index_version = %s, embedding_model = %s WHERE id = %s",
            (literal, index_version, model, row_id),
        )

    def bump_index(self, conn) -> int:
        row = conn.execute(
            "UPDATE kb.index_state SET index_version = index_version + 1, updated_at = now() WHERE id = 1 "
            "RETURNING index_version"
        ).fetchone()
        return row["index_version"]

    def index_version(self) -> int:
        with self.pool.connection() as conn:
            return conn.execute("SELECT index_version FROM kb.index_state WHERE id = 1").fetchone()["index_version"]

    def passage_count(self) -> int:
        with self.pool.connection() as conn:
            return conn.execute("SELECT count(*) AS n FROM kb.passages WHERE status='active'").fetchone()["n"]

    # ---------------- reviewers ----------------
    def reviewers(self, conn=None) -> list[dict]:
        if conn is None:
            with self.pool.connection() as own:
                return self.reviewers(own)
        rows = conn.execute(
                """SELECT r.reviewer_id, r.display_name, r.roles, r.expertise, r.conflict_products, r.capacity,
                          r.active,
                          (SELECT count(*) FROM review.cases c
                            WHERE c.assigned_reviewer = r.reviewer_id
                              AND c.status IN ('in_review','awaiting_second_review','awaiting_adjudication')) AS load
                   FROM review.reviewers r ORDER BY r.reviewer_id"""
        ).fetchall()
        return rows

    def reviewer(self, reviewer_id: str, conn=None) -> dict | None:
        sql = """SELECT r.*, (SELECT count(*) FROM review.cases c WHERE c.assigned_reviewer = r.reviewer_id
                   AND c.status IN ('in_review','awaiting_second_review','awaiting_adjudication')) AS load
                 FROM review.reviewers r WHERE r.reviewer_id = %s"""
        if conn is not None:
            return conn.execute(sql, (reviewer_id,)).fetchone()
        with self.pool.connection() as own:
            return own.execute(sql, (reviewer_id,)).fetchone()

    def seed_reviewer(self, conn, row: dict) -> None:
        conn.execute(
            """INSERT INTO review.reviewers (reviewer_id, display_name, roles, expertise, conflict_products, capacity)
               VALUES (%(reviewer_id)s, %(display_name)s, %(roles)s, %(expertise)s, %(conflict_products)s, %(capacity)s)
               ON CONFLICT (reviewer_id) DO NOTHING""",
            row,
        )

    def update_reviewer(self, reviewer_id: str, fields: dict) -> bool:
        assignments = ", ".join(f"{key} = %({key})s" for key in fields)
        params = {**fields, "reviewer_id": reviewer_id}
        with self.tx() as conn:
            cur = conn.execute(
                f"UPDATE review.reviewers SET {assignments}, updated_at = now() WHERE reviewer_id = %(reviewer_id)s",
                params,
            )
        return cur.rowcount == 1

    # ---------------- cases ----------------
    def next_id(self, conn, sequence: str, prefix: str) -> str:
        number = conn.execute(f"SELECT nextval('review.{sequence}') AS n").fetchone()["n"]
        return f"{prefix}-{number:06d}"

    def insert_case(self, conn, row: dict) -> None:
        conn.execute(
            """INSERT INTO review.cases (case_id, workflow_id, query_redacted, question_sha256, normalized_key,
                   product, requester_id, draft_answer, evidence, evidence_keys, uncertainty_reason, triggers,
                   risk_tier, queue, priority, required_reviews, pii_redacted, assigned_reviewer, status,
                   duplicate_of, first_reviewed_at)
               VALUES (%(case_id)s, %(workflow_id)s, %(query_redacted)s, %(question_sha256)s, %(normalized_key)s,
                   %(product)s, %(requester_id)s, %(draft_answer)s, %(evidence)s, %(evidence_keys)s,
                   %(uncertainty_reason)s, %(triggers)s, %(risk_tier)s, %(queue)s, %(priority)s,
                   %(required_reviews)s, %(pii_redacted)s, %(assigned_reviewer)s, %(status)s, %(duplicate_of)s,
                   NULL)""",
            {**row, "evidence": Jsonb(row["evidence"])},
        )

    def case(self, case_id: str, conn=None, lock: bool = False) -> dict | None:
        sql = "SELECT * FROM review.cases WHERE case_id = %s" + (" FOR UPDATE" if lock else "")
        if conn is not None:
            return conn.execute(sql, (case_id,)).fetchone()
        with self.pool.connection() as own:
            return own.execute(sql, (case_id,)).fetchone()

    def list_cases(self, *, queue: str | None = None, status: str | None = None,
                   assigned_to: str | None = None, limit: int = 200) -> list[dict]:
        sql = """SELECT case_id, workflow_id, product, queue, priority, status, risk_tier, triggers,
                        required_reviews, assigned_reviewer, duplicate_of, pii_redacted, created_at, version
                 FROM review.cases
                 WHERE (%(queue)s::text IS NULL OR queue = %(queue)s::text)
                   AND (%(status)s::text IS NULL OR status = %(status)s::text)
                   AND (%(assigned)s::text IS NULL OR assigned_reviewer = %(assigned)s::text)
                 ORDER BY priority, created_at
                 LIMIT %(limit)s"""
        with self.pool.connection() as conn:
            rows = conn.execute(sql, {"queue": queue, "status": status, "assigned": assigned_to, "limit": limit}).fetchall()
        return [_iso(r, "created_at") for r in rows]

    def open_for_queues(self, queues: list[str]) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT case_id, queue, priority, product, triggers, required_reviews, status, assigned_reviewer,
                          duplicate_of, pii_redacted, created_at, version
                   FROM review.cases
                   WHERE status IN ('open','awaiting_second_review','awaiting_evidence') AND queue = ANY(%s)
                   ORDER BY priority, created_at""",
                (queues,),
            ).fetchall()
        return [_iso(r, "created_at") for r in rows]

    def update_case(self, conn, case_id: str, fields: dict, expected_version: int | None) -> int:
        current = conn.execute("SELECT version FROM review.cases WHERE case_id = %s FOR UPDATE", (case_id,)).fetchone()
        if current is None:
            raise GovernanceError(404, "CASE_NOT_FOUND", "no such case")
        if expected_version is not None and expected_version != current["version"]:
            raise GovernanceError(409, "VERSION_CONFLICT",
                                  f"case changed (version {current['version']}, you sent {expected_version}); reload")
        assignments = ", ".join(f"{key} = %({key})s" for key in fields)
        params = {**fields, "case_id": case_id}
        row = conn.execute(
            f"UPDATE review.cases SET {assignments}, version = version + 1, updated_at = now() "
            f"WHERE case_id = %(case_id)s RETURNING version",
            params,
        ).fetchone()
        return row["version"]

    def similar_cases(self, normalized_key: str, product: str) -> list[dict]:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT case_id, normalized_key, product, created_at FROM review.cases "
                "WHERE normalized_key = %s AND product = %s ORDER BY created_at, case_id",
                (normalized_key, product),
            ).fetchall()

    # ---------------- decisions (append-only) ----------------
    def insert_decision(self, conn, row: dict) -> int:
        result = conn.execute(
            """INSERT INTO review.decisions (case_id, reviewer_id, kind, decision, correction, claim_value,
                   rationale, source_reference, consent_scope)
               VALUES (%(case_id)s, %(reviewer_id)s, %(kind)s, %(decision)s, %(correction)s, %(claim_value)s,
                   %(rationale)s, %(source_reference)s, %(consent_scope)s)
               RETURNING decision_id""",
            row,
        ).fetchone()
        return result["decision_id"]

    def decisions_conn(self, conn, case_id: str) -> list[dict]:
        return conn.execute(
            "SELECT * FROM review.decisions WHERE case_id = %s ORDER BY decision_id", (case_id,)
        ).fetchall()

    def decisions(self, case_id: str) -> list[dict]:
        with self.pool.connection() as conn:
            rows = self.decisions_conn(conn, case_id)
        return [_iso(r, "reviewed_at") for r in rows]

    # ---------------- publication changes ----------------
    def insert_change(self, conn, row: dict) -> str:
        change_id = self.next_id(conn, "change_seq", "CHG")
        conn.execute(
            """INSERT INTO review.changes (change_id, case_id, passage_key, product, proposed_by, source_owner,
                   source_version, new_version, new_content, new_claim_value, new_content_sha256, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (change_id, row["case_id"], row["passage_key"], row["product"], row["proposed_by"],
             row["source_owner"], row["source_version"], row["new_version"], row["new_content"],
             row["new_claim_value"], row["new_content_sha256"], row["status"]),
        )
        return change_id

    def change(self, change_id: str, conn=None, lock: bool = False) -> dict | None:
        sql = "SELECT * FROM review.changes WHERE change_id = %s" + (" FOR UPDATE" if lock else "")
        if conn is not None:
            return conn.execute(sql, (change_id,)).fetchone()
        with self.pool.connection() as own:
            return own.execute(sql, (change_id,)).fetchone()

    def list_changes(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT change_id, case_id, passage_key, product, proposed_by, source_owner, source_version,
                          new_version, new_claim_value, new_content, index_version, evaluation_ref, rollback_ref, status,
                          created_at, updated_at
                   FROM review.changes ORDER BY created_at DESC, change_id DESC"""
            ).fetchall()
        return [_iso(r, "created_at", "updated_at") for r in rows]

    def update_change(self, conn, change_id: str, fields: dict) -> None:
        assignments = ", ".join(f"{key} = %({key})s" for key in fields)
        conn.execute(
            f"UPDATE review.changes SET {assignments}, updated_at = now() WHERE change_id = %(change_id)s",
            {**fields, "change_id": change_id},
        )

    def approvals(self, change_id: str, conn=None) -> list[dict]:
        sql = "SELECT * FROM review.approvals WHERE change_id = %s ORDER BY approval_id"
        if conn is not None:
            return conn.execute(sql, (change_id,)).fetchall()
        with self.pool.connection() as own:
            return own.execute(sql, (change_id,)).fetchall()

    def insert_approval(self, conn, row: dict) -> None:
        conn.execute(
            """INSERT INTO review.approvals (change_id, approver_id, approver_role, decision, rationale)
               VALUES (%(change_id)s, %(approver_id)s, %(approver_role)s, %(decision)s, %(rationale)s)""",
            row,
        )

    # ---------------- metrics ----------------
    def metrics(self) -> dict:
        with self.pool.connection() as conn:
            totals = conn.execute(
                """SELECT count(*) AS total,
                          count(*) FILTER (WHERE duplicate_of IS NOT NULL) AS duplicates,
                          count(*) FILTER (WHERE pii_redacted) AS pii_cases,
                          count(*) FILTER (WHERE risk_tier = 'high') AS high_risk_cases,
                          count(*) FILTER (WHERE final_decision IS NOT NULL) AS decided,
                          count(*) FILTER (WHERE final_decision = 'accept') AS accepted,
                          count(*) FILTER (WHERE final_decision = 'amend') AS amended,
                          count(*) FILTER (WHERE final_decision = 'reject') AS rejected,
                          avg(EXTRACT(EPOCH FROM (first_reviewed_at - created_at)))
                              FILTER (WHERE first_reviewed_at IS NOT NULL) AS time_to_first_review_s,
                          avg(EXTRACT(EPOCH FROM (closed_at - created_at)))
                              FILTER (WHERE closed_at IS NOT NULL) AS time_to_close_s
                   FROM review.cases"""
            ).fetchone()
            queues = conn.execute(
                """SELECT queue,
                          count(*) FILTER (WHERE status IN ('open','in_review','awaiting_second_review',
                              'awaiting_adjudication','awaiting_evidence')) AS open_cases,
                          count(*) AS total
                   FROM review.cases GROUP BY queue ORDER BY queue"""
            ).fetchall()
            changes = conn.execute(
                "SELECT status, count(*) AS n FROM review.changes GROUP BY status ORDER BY status"
            ).fetchall()
            adjudications = conn.execute(
                "SELECT count(*) AS n FROM review.decisions WHERE kind = 'adjudication'"
            ).fetchone()["n"]
            finals = conn.execute(
                """SELECT case_id, reviewer_id, decision, correction, claim_value, source_reference, consent_scope
                   FROM review.decisions WHERE kind = 'review' AND decision IN ('accept','amend','reject')
                   ORDER BY case_id, decision_id"""
            ).fetchall()
        by_case: dict[str, list[dict]] = {}
        for row in finals:
            by_case.setdefault(row["case_id"], []).append(row)
        two_review = [v for v in by_case.values() if len(v) == 2]
        agreed = sum(1 for a, b in two_review if all(a[k] == b[k] for k in ("decision", "correction", "claim_value", "source_reference")))
        out = {k: (float(v) if isinstance(v, Decimal) else v) for k, v in totals.items()}
        out["time_to_first_review_s"] = round(out["time_to_first_review_s"] or 0.0, 1)
        out["time_to_close_s"] = round(out["time_to_close_s"] or 0.0, 1)
        out["acceptance_rate"] = round(out["accepted"] / out["decided"], 4) if out["decided"] else 0.0
        out["two_review_cases"] = len(two_review)
        out["inter_reviewer_agreement"] = round(agreed / len(two_review), 4) if two_review else None
        out["adjudications"] = adjudications
        out["queues"] = queues
        out["changes_by_status"] = {r["status"]: r["n"] for r in changes}
        out["generated_at"] = datetime.now(timezone.utc).isoformat()
        return out
