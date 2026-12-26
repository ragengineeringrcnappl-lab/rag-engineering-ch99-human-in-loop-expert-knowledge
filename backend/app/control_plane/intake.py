"""Case intake. The data plane posts a review trigger here. The control plane creates the case and routes it.

Routing runs under a transaction-scoped advisory lock, so two intakes cannot both fill the last slot of a
reviewer's capacity. The case row, its routing decision and its audit event commit together.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.agents import audit_agent, recurrence_agent, routing_agent
from app.agents.privacy_agent import redact
from app.models import CaseCreated, CaseIntake
from app.runtime import Deps

ROUTING_LOCK_KEY = 9901


def _view(row: dict) -> routing_agent.ReviewerView:
    return routing_agent.ReviewerView(
        reviewer_id=row["reviewer_id"], roles=tuple(row["roles"]), expertise=tuple(row["expertise"]),
        conflict_products=tuple(row["conflict_products"]), capacity=row["capacity"], load=row["load"],
        active=row["active"],
    )


def create_case(deps: Deps, payload: CaseIntake, *, actor: dict, now: datetime | None = None) -> CaseCreated:
    store = deps.store
    now = now or datetime.now(timezone.utc)
    product = payload.product or "unspecified"
    redaction = redact(payload.redacted_query)  # defence in depth: the control plane redacts too
    query = redaction.text
    pii = payload.pii_redacted or redaction.changed

    with store.tx() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (ROUTING_LOCK_KEY,))
        duplicate_of = None
        if deps.flags["duplicate_detection_enabled"]:
            similar = store.similar_cases(payload.normalized_key, product)
            duplicate_of = recurrence_agent.find_duplicate(
                payload.normalized_key, product, similar, now=now, window_days=deps.settings.duplicate_window_days
            )
        views = [_view(r) for r in store.reviewers(conn)]
        routing = routing_agent.choose_reviewer(
            views, role="medical_reviewer", queue=payload.queue, product=product,
            requester_id=payload.requester_id,
        )
        status = "in_review" if routing.reviewer_id else "open"
        case_id = store.next_id(conn, "case_seq", "CASE")
        store.insert_case(conn, {
            "case_id": case_id,
            "workflow_id": payload.workflow_id,
            "query_redacted": query,
            "question_sha256": payload.question_sha256,
            "normalized_key": payload.normalized_key,
            "product": product,
            "requester_id": payload.requester_id,
            "draft_answer": payload.draft_answer,
            "evidence": payload.evidence,
            "evidence_keys": payload.evidence_keys,
            "uncertainty_reason": payload.uncertainty_reason,
            "triggers": payload.triggers,
            "risk_tier": payload.risk_tier,
            "queue": payload.queue,
            "priority": payload.priority,
            "required_reviews": payload.required_reviews,
            "pii_redacted": pii,
            "assigned_reviewer": routing.reviewer_id,
            "status": status,
            "duplicate_of": duplicate_of,
        })
        audit_agent.record(
            deps.audit, service="control-plane", action="case.create", resource=case_id,
            outcome=status, actor=actor, reason_code=",".join(payload.triggers),
            detail={"queue": payload.queue, "priority": payload.priority, "assigned": routing.reviewer_id,
                    "duplicate_of": duplicate_of, "pii_redacted": pii, "routing": routing.log},
            conn=conn,
        )
    return CaseCreated(
        case_id=case_id, status=status, assigned_reviewer=routing.reviewer_id, queue=payload.queue,
        priority=payload.priority, duplicate_of=duplicate_of, routing_log=routing.log,
    )
