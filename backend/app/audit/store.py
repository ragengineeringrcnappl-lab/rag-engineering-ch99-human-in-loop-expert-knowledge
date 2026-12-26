"""Append-only audit trail. The database trigger in db/schema.sql rejects UPDATE and DELETE.

Audit rows never contain the question text, the draft answer or the reviewer rationale. Only a
SHA-256 of the question is stored, so the trail cannot leak patient-adjacent material.
"""

from __future__ import annotations

import hashlib

from psycopg.types.json import Jsonb


class AuditStore:
    def __init__(self, pool):
        self.pool = pool

    def record(
        self,
        *,
        service: str,
        action: str,
        resource: str,
        outcome: str,
        actor_id: str | None = None,
        actor_roles: list[str] | None = None,
        request_id: str | None = None,
        reason_code: str | None = None,
        question: str | None = None,
        detail: dict | None = None,
        conn=None,
    ) -> None:
        question_hash = hashlib.sha256(question.encode("utf-8")).hexdigest() if question else None
        sql = """INSERT INTO audit.events
                 (service, action, resource, outcome, actor_id, actor_roles, request_id, reason_code,
                  question_sha256, detail)
                 VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"""
        params = (
            service, action, resource, outcome, actor_id, list(actor_roles or []), request_id,
            reason_code, question_hash, Jsonb(detail or {}),
        )
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.pool.connection() as own:
            own.execute(sql, params)

    def list_events(self, limit: int = 100) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT * FROM audit.events ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
        for row in rows:
            row["event_time"] = row["event_time"].isoformat()
        return rows
