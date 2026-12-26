"""Audit agent. Writes one append-only event per decision. Never stores question, draft or rationale text."""

from __future__ import annotations


def record(audit, *, service: str, action: str, resource: str, outcome: str, actor: dict | None = None,
           request_id: str | None = None, reason_code: str | None = None, question: str | None = None,
           detail: dict | None = None, conn=None) -> None:
    audit.record(
        service=service,
        action=action,
        resource=resource,
        outcome=outcome,
        actor_id=(actor or {}).get("sub"),
        actor_roles=(actor or {}).get("roles", []),
        request_id=request_id,
        reason_code=reason_code,
        question=question,
        detail=detail,
        conn=conn,
    )
