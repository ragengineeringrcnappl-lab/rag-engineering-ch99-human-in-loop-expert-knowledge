"""Shared test data builders."""

from __future__ import annotations

from app.models import CaseIntake


def intake(*, product="Veloxa", queue="low_confidence", requester="req-amara", triggers=None,
           risk="low", priority=3, required=1, query="What is the storage temperature for Veloxa?",
           keys=("VLX-STORAGE",), normalized="k-storage-veloxa") -> CaseIntake:
    return CaseIntake(
        workflow_id="wf-test", requester_id=requester, product=product, redacted_query=query,
        question_sha256="0" * 64, normalized_key=normalized, draft_answer="draft text",
        evidence=[{"passage_key": k, "product": product, "topic": "storage", "claim_value": "x",
                   "version": 1, "origin": "label", "score": 0.4} for k in keys],
        evidence_keys=list(keys), uncertainty_reason="test", triggers=list(triggers or ["LOW_CONFIDENCE"]),
        risk_tier=risk, queue=queue, priority=priority, required_reviews=required,
    )


def actor(sub, *roles):
    return {"sub": sub, "roles": list(roles)}
