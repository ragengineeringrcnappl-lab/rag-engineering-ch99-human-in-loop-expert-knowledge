"""Feedback application (consent, no-op rejection) and adjudication permissions."""

import pytest

from app.agents.adjudication_agent import plan_adjudication
from app.agents.feedback_agent import apply_feedback
from app.agents.review_agent import CaseState, DecisionInput
from app.errors import GovernanceError

CURRENT = "The maximum daily dose of Veloxa for adults is 15 mg per day."


def test_reusable_feedback_produces_a_labelled_candidate_with_a_digest():
    out = apply_feedback(current_content=CURRENT, correction="Adults: the maximum daily dose is 20 mg per day.",
                         claim_value="20 mg per day", source_reference="VLX-DOSE-USPI", consent_scope="reusable")
    assert "Source reference: VLX-DOSE-USPI" in out["content"]
    assert "Expert-corrected synthetic content" in out["content"]
    assert out["claim_value"] == "20 mg per day"
    assert len(out["content_sha256"]) == 64


def test_feedback_without_reusable_consent_never_becomes_a_candidate():
    with pytest.raises(GovernanceError) as exc:
        apply_feedback(current_content=CURRENT, correction="Adults: the maximum daily dose is 20 mg per day.",
                       claim_value="20 mg", source_reference="VLX-DOSE-USPI", consent_scope="case_only")
    assert exc.value.status == 409 and exc.value.code == "CONSENT_REQUIRED"


def test_a_correction_identical_to_the_approved_text_is_a_no_op_and_is_refused():
    with pytest.raises(GovernanceError) as exc:
        apply_feedback(current_content=CURRENT, correction=CURRENT.replace(" [Source", ""),
                       claim_value="15 mg", source_reference="VLX-DOSE-LEAFLET", consent_scope="reusable")
    assert exc.value.code == "NO_CHANGE"


def _case():
    return CaseState(case_id="CASE-000009", status="awaiting_adjudication", version=3, assigned_reviewer=None,
                     required_reviews=2, queue="source_conflict", priority=2,
                     evidence_keys=["VLX-DOSE-USPI"], requester_id="req-amara", product="Veloxa")


def _inp(decision="amend", consent="reusable"):
    return DecisionInput(decision=decision, rationale="The medical lead reviewed both sources today.",
                         correction="Adults: the maximum daily dose is 20 mg per day.",
                         claim_value="20 mg per day", source_reference="VLX-DOSE-USPI", consent_scope=consent)


PRIOR = [{"kind": "review", "reviewer_id": "rev-okafor"}, {"kind": "review", "reviewer_id": "rev-osei"}]


def test_adjudicator_decides_a_conflict_and_proposes_a_change_when_reusable():
    plan = plan_adjudication(_case(), "adj-morales", ["adjudicator"], _inp(), PRIOR)
    assert plan.kind == "adjudication" and plan.closes
    assert plan.new_status == "publication_pending" and plan.create_change is True


def test_only_an_adjudicator_role_can_adjudicate():
    with pytest.raises(GovernanceError) as exc:
        plan_adjudication(_case(), "rev-osei", ["medical_reviewer"], _inp(), PRIOR)
    assert exc.value.status == 403 and exc.value.code == "ROLE_REQUIRED"


def test_a_reviewer_who_decided_on_the_case_cannot_also_adjudicate_it():
    with pytest.raises(GovernanceError) as exc:
        plan_adjudication(_case(), "rev-okafor", ["adjudicator", "medical_reviewer"], _inp(), PRIOR)
    assert exc.value.code == "SEPARATION_OF_DUTIES"


def test_adjudication_requires_the_case_to_be_awaiting_adjudication():
    case = _case()
    case.status = "in_review"
    with pytest.raises(GovernanceError) as exc:
        plan_adjudication(case, "adj-morales", ["adjudicator"], _inp(), PRIOR)
    assert exc.value.code == "NOT_AWAITING_ADJUDICATION"


def test_an_adjudication_cannot_be_a_request_for_evidence():
    with pytest.raises(GovernanceError) as exc:
        plan_adjudication(_case(), "adj-morales", ["adjudicator"], _inp(decision="request_evidence"), PRIOR)
    assert exc.value.code == "INVALID_DECISION"
