"""Adjudication agent. Resolves conflicting final reviews. A medical lead decides, never last-write-wins.

Only an adjudicator can decide, and only when the case is awaiting_adjudication. The adjudicator must
not be one of the reviewers who already decided on the case (separation of duties).
"""

from __future__ import annotations

from app.agents.review_agent import (
    CLOSED_STATUS,
    FINAL_DECISIONS,
    CaseState,
    DecisionInput,
    ReviewPlan,
    validate_input,
)
from app.errors import GovernanceError


def plan_adjudication(case: CaseState, adjudicator_id: str, roles: list[str], inp: DecisionInput,
                      prior_reviews: list[dict]) -> ReviewPlan:
    validate_input(inp, case.evidence_keys)
    if "adjudicator" not in roles:
        raise GovernanceError(403, "ROLE_REQUIRED", "role adjudicator is required")
    if case.status != "awaiting_adjudication":
        raise GovernanceError(409, "NOT_AWAITING_ADJUDICATION", f"case is {case.status}")
    if inp.decision not in FINAL_DECISIONS:
        raise GovernanceError(422, "INVALID_DECISION", "an adjudication must be accept, amend or reject")
    reviewers = {p["reviewer_id"] for p in prior_reviews if p["kind"] == "review"}
    if adjudicator_id in reviewers:
        raise GovernanceError(403, "SEPARATION_OF_DUTIES", "an adjudicator cannot be one of the reviewers")
    return _adjudicated(inp, case)


def _adjudicated(inp: DecisionInput, case: CaseState) -> ReviewPlan:
    create_change = inp.decision == "amend" and inp.consent_scope == "reusable"
    status = "publication_pending" if create_change else CLOSED_STATUS[inp.decision]
    return ReviewPlan("adjudication", inp.decision, status, case.assigned_reviewer, case.queue, case.priority,
                      True, inp.decision, inp.consent_scope, False, create_change,
                      ["adjudicated by the medical lead; conflicting reviews did not decide the outcome"])
