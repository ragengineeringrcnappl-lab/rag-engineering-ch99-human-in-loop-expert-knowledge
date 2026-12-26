"""Review agent. Applies one reviewer decision to a case. Pure: it returns a plan, the store persists it.

State machine (simplified):

    open --claim--> in_review --accept/amend/reject--> closed_* (or awaiting_second_review if two reviews are required)
    in_review --request_evidence--> awaiting_evidence --claim--> in_review
    in_review --escalate--> open (queue high_risk, priority 1)
    awaiting_second_review --second decision agrees--> closed_*
    awaiting_second_review --second decision disagrees--> awaiting_adjudication (never last-write-wins)
    closed_amended with reusable consent --> publication_pending (a change is proposed)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.agents.privacy_agent import redact
from app.errors import GovernanceError

FINAL_DECISIONS = ("accept", "amend", "reject")
DECISIONS = FINAL_DECISIONS + ("request_evidence", "escalate")
CLOSED_STATUS = {"accept": "closed_accepted", "amend": "closed_amended", "reject": "closed_rejected"}
ACTIVE_STATUSES = ("in_review", "awaiting_second_review")
CLAIMABLE_STATUSES = ("open", "awaiting_evidence", "awaiting_second_review")
MIN_RATIONALE = 10
MIN_CORRECTION = 20
CONSENT_SCOPES = ("case_only", "reusable")


@dataclass
class DecisionInput:
    decision: str
    rationale: str
    correction: str | None = None
    claim_value: str | None = None
    source_reference: str | None = None
    consent_scope: str = "case_only"


@dataclass
class CaseState:
    case_id: str
    status: str
    version: int
    assigned_reviewer: str | None
    required_reviews: int
    queue: str
    priority: int
    evidence_keys: list[str]
    requester_id: str
    product: str
    first_reviewed_at: object | None = None


@dataclass
class ReviewPlan:
    kind: str
    decision: str
    new_status: str
    assigned_reviewer: str | None
    queue: str
    priority: int
    closes: bool
    final_decision: str | None
    final_consent: str | None
    set_first_review: bool
    create_change: bool
    notes: list[str] = field(default_factory=list)


def _norm(text: str | None) -> str:
    return " ".join((text or "").split()).lower()


def agree(first: dict, second: DecisionInput) -> bool:
    return (
        first["decision"] == second.decision
        and _norm(first.get("correction")) == _norm(second.correction)
        and _norm(first.get("claim_value")) == _norm(second.claim_value)
        and (first.get("source_reference") or None) == (second.source_reference or None)
        and first.get("consent_scope") == second.consent_scope
    )


def validate_input(inp: DecisionInput, evidence_keys: list[str]) -> None:
    if inp.decision not in DECISIONS:
        raise GovernanceError(422, "INVALID_DECISION", f"decision must be one of {list(DECISIONS)}")
    if inp.consent_scope not in CONSENT_SCOPES:
        raise GovernanceError(422, "INVALID_CONSENT", "consent_scope must be case_only or reusable")
    if len((inp.rationale or "").strip()) < MIN_RATIONALE:
        raise GovernanceError(422, "RATIONALE_REQUIRED", f"rationale must have at least {MIN_RATIONALE} characters")
    for text in (inp.rationale, inp.correction, inp.claim_value, inp.source_reference):
        if text and redact(text).changed:
            raise GovernanceError(422, "PII_IN_DECISION", "remove patient-identifying text from the decision")
    if inp.decision == "amend":
        if len((inp.correction or "").strip()) < MIN_CORRECTION:
            raise GovernanceError(422, "CORRECTION_REQUIRED", f"a correction needs at least {MIN_CORRECTION} characters")
        if not (inp.claim_value or "").strip():
            raise GovernanceError(422, "CLAIM_VALUE_REQUIRED", "an amendment must state the corrected claim_value")
        if inp.source_reference not in evidence_keys:
            raise GovernanceError(422, "SOURCE_REFERENCE_INVALID",
                                  "source_reference must be a passage shown as evidence (the passage being corrected)")


def plan_review(case: CaseState, reviewer_id: str, inp: DecisionInput, prior_reviews: list[dict]) -> ReviewPlan:
    validate_input(inp, case.evidence_keys)
    if case.status not in ACTIVE_STATUSES:
        raise GovernanceError(409, "CASE_NOT_OPEN", f"case is {case.status}; claim it before deciding")
    if case.assigned_reviewer != reviewer_id:
        raise GovernanceError(403, "NOT_ASSIGNED", "only the assigned reviewer can decide on this case")

    set_first = case.first_reviewed_at is None
    if inp.decision == "request_evidence":
        return ReviewPlan("review", inp.decision, "awaiting_evidence", None, case.queue, case.priority,
                          False, None, None, set_first, False, ["returned to queue for more evidence"])
    if inp.decision == "escalate":
        return ReviewPlan("review", inp.decision, "open", None, "high_risk", 1,
                          False, None, None, set_first, False, ["escalated to high_risk queue, priority 1"])

    prior_finals = [p for p in prior_reviews if p["kind"] == "review" and p["decision"] in FINAL_DECISIONS]
    if any(p["reviewer_id"] == reviewer_id for p in prior_finals):
        raise GovernanceError(409, "DUPLICATE_DECISION", "this reviewer already made a final decision on the case")

    if case.required_reviews == 2 and not prior_finals:
        return ReviewPlan("review", inp.decision, "awaiting_second_review", None, case.queue, case.priority,
                          False, None, None, set_first, False, ["first of two required reviews recorded"])

    if case.required_reviews == 2 and prior_finals:
        first = prior_finals[0]
        if not agree(first, inp):
            return ReviewPlan("review", inp.decision, "awaiting_adjudication", None, case.queue, case.priority,
                              False, None, None, set_first, False,
                              ["second review disagrees with the first; routed to adjudication"])
        consent = "reusable" if (first.get("consent_scope") == "reusable" and inp.consent_scope == "reusable") else "case_only"
        return _close(inp, consent, case, set_first, ["second review agrees with the first"])

    return _close(inp, inp.consent_scope, case, set_first, ["single review closes the case"])


def _close(inp: DecisionInput, consent: str, case: CaseState, set_first: bool, notes: list[str]) -> ReviewPlan:
    create_change = inp.decision == "amend" and consent == "reusable"
    status = "publication_pending" if create_change else CLOSED_STATUS[inp.decision]
    if create_change:
        notes = notes + ["reusable consent: a publication change is proposed for approval"]
    elif inp.decision == "amend":
        notes = notes + ["consent is case_only: the correction stays on this case and is not published"]
    return ReviewPlan("review", inp.decision, status, case.assigned_reviewer, case.queue, case.priority,
                      True, inp.decision, consent, set_first, create_change, notes)


def plan_claim(case: CaseState, reviewer_id: str, prior_reviews: list[dict], *, reviewer_is_eligible: bool) -> str:
    """Returns the status after a claim, or raises when the claim is not allowed."""
    if case.status not in CLAIMABLE_STATUSES:
        raise GovernanceError(409, "NOT_CLAIMABLE", f"case is {case.status}")
    if case.assigned_reviewer and case.assigned_reviewer != reviewer_id:
        raise GovernanceError(409, "ALREADY_CLAIMED", "case is already assigned to another reviewer")
    if not reviewer_is_eligible:
        raise GovernanceError(403, "NOT_ELIGIBLE", "reviewer is not eligible for this queue or product")
    has_first = any(p["kind"] == "review" and p["decision"] in FINAL_DECISIONS for p in prior_reviews)
    return "awaiting_second_review" if has_first else "in_review"
