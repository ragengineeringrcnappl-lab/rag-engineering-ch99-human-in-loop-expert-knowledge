"""Review state machine: queue, claim, decide, second review, consent and input validation."""

import pytest

from app.agents.review_agent import CaseState, DecisionInput, plan_claim, plan_review
from app.errors import GovernanceError

EVIDENCE = ["VLX-DOSE-USPI", "VLX-DOSE-LEAFLET"]
GOOD_RATIONALE = "The USPI is the approved source and the leaflet disagrees."


def case(status="in_review", assigned="rev-osei", required=1, queue="source_conflict", first=None):
    return CaseState(case_id="CASE-000001", status=status, version=1, assigned_reviewer=assigned,
                     required_reviews=required, queue=queue, priority=2, evidence_keys=list(EVIDENCE),
                     requester_id="req-amara", product="Veloxa", first_reviewed_at=first)


def amend(**overrides):
    base = dict(decision="amend", rationale=GOOD_RATIONALE,
                correction="Adults: maximum daily dose is 20 mg, as stated in the USPI.",
                claim_value="20 mg per day", source_reference="VLX-DOSE-USPI", consent_scope="reusable")
    base.update(overrides)
    return DecisionInput(**base)


def test_accept_closes_a_single_review_case():
    plan = plan_review(case(), "rev-osei", DecisionInput("accept", GOOD_RATIONALE), [])
    assert plan.closes and plan.new_status == "closed_accepted" and plan.final_decision == "accept"
    assert plan.create_change is False


def test_reject_closes_as_rejected_and_proposes_nothing():
    plan = plan_review(case(), "rev-osei", DecisionInput("reject", GOOD_RATIONALE), [])
    assert plan.new_status == "closed_rejected" and plan.create_change is False


def test_amendment_with_reusable_consent_proposes_a_publication_change():
    plan = plan_review(case(), "rev-osei", amend(), [])
    assert plan.new_status == "publication_pending" and plan.create_change is True
    assert plan.final_consent == "reusable"


def test_amendment_with_case_only_consent_is_not_published():
    plan = plan_review(case(), "rev-osei", amend(consent_scope="case_only"), [])
    assert plan.new_status == "closed_amended" and plan.create_change is False
    assert any("case_only" in note for note in plan.notes)


def test_request_evidence_returns_the_case_to_the_queue_unassigned():
    plan = plan_review(case(), "rev-osei", DecisionInput("request_evidence", GOOD_RATIONALE), [])
    assert plan.new_status == "awaiting_evidence" and plan.assigned_reviewer is None and not plan.closes


def test_escalate_moves_the_case_to_the_high_risk_queue_at_priority_one():
    plan = plan_review(case(), "rev-osei", DecisionInput("escalate", GOOD_RATIONALE), [])
    assert plan.queue == "high_risk" and plan.priority == 1 and plan.new_status == "open"


def test_first_of_two_required_reviews_waits_for_a_second_reviewer():
    plan = plan_review(case(required=2, queue="high_risk"), "rev-osei",
                       DecisionInput("accept", GOOD_RATIONALE), [])
    assert plan.new_status == "awaiting_second_review" and not plan.closes and plan.set_first_review


def test_agreeing_second_review_closes_the_case():
    first = {"kind": "review", "reviewer_id": "rev-okafor", "decision": "accept", "correction": None,
             "claim_value": None, "source_reference": None, "consent_scope": "case_only"}
    plan = plan_review(case(status="awaiting_second_review", assigned="rev-patel", required=2, queue="high_risk"), "rev-patel",
                       DecisionInput("accept", GOOD_RATIONALE), [first])
    assert plan.closes and plan.new_status == "closed_accepted"


def test_disagreeing_second_review_goes_to_adjudication_and_never_last_write_wins():
    first = {"kind": "review", "reviewer_id": "rev-okafor", "decision": "accept", "correction": None,
             "claim_value": None, "source_reference": None, "consent_scope": "case_only"}
    plan = plan_review(case(status="awaiting_second_review", assigned="rev-patel", required=2, queue="high_risk"),
                       "rev-patel", DecisionInput("reject", GOOD_RATIONALE), [first])
    assert plan.new_status == "awaiting_adjudication"
    assert plan.closes is False and plan.final_decision is None


def test_two_amendments_that_differ_in_claim_value_need_adjudication():
    first = {"kind": "review", "reviewer_id": "rev-okafor", "decision": "amend",
             "correction": "Adults: maximum daily dose is 20 mg, as stated in the USPI.", "claim_value": "20 mg per day",
             "source_reference": "VLX-DOSE-USPI", "consent_scope": "reusable"}
    plan = plan_review(case(status="awaiting_second_review", assigned="rev-patel", required=2, queue="high_risk"),
                       "rev-patel", amend(claim_value="15 mg per day"), [first])
    assert plan.new_status == "awaiting_adjudication"


def test_disagreement_on_consent_alone_goes_to_adjudication():
    first = {"kind": "review", "reviewer_id": "rev-okafor", "decision": "amend",
             "correction": "Adults: maximum daily dose is 20 mg, as stated in the USPI.", "claim_value": "20 mg per day",
             "source_reference": "VLX-DOSE-USPI", "consent_scope": "case_only"}
    plan = plan_review(case(status="awaiting_second_review", assigned="rev-patel", required=2, queue="high_risk"),
                       "rev-patel", amend(), [first])
    assert plan.new_status == "awaiting_adjudication" and plan.closes is False


def test_a_reviewer_cannot_decide_a_case_assigned_to_someone_else():
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(assigned="rev-lin"), "rev-osei", DecisionInput("accept", GOOD_RATIONALE), [])
    assert exc.value.status == 403 and exc.value.code == "NOT_ASSIGNED"


def test_a_closed_case_cannot_be_decided_again():
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(status="closed_accepted"), "rev-osei", DecisionInput("accept", GOOD_RATIONALE), [])
    assert exc.value.status == 409 and exc.value.code == "CASE_NOT_OPEN"


def test_the_same_reviewer_cannot_make_two_final_decisions():
    prior = [{"kind": "review", "reviewer_id": "rev-osei", "decision": "accept", "correction": None,
              "claim_value": None, "source_reference": None, "consent_scope": "case_only"}]
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(status="awaiting_second_review", assigned="rev-osei", required=2), "rev-osei",
                    DecisionInput("accept", GOOD_RATIONALE), prior)
    assert exc.value.code == "DUPLICATE_DECISION"


@pytest.mark.parametrize("override, code", [
    ({"correction": "too short"}, "CORRECTION_REQUIRED"),
    ({"claim_value": " "}, "CLAIM_VALUE_REQUIRED"),
    ({"source_reference": "VLX-STORAGE"}, "SOURCE_REFERENCE_INVALID"),
    ({"source_reference": None}, "SOURCE_REFERENCE_INVALID"),
    ({"rationale": "tiny"}, "RATIONALE_REQUIRED"),
    ({"consent_scope": "public"}, "INVALID_CONSENT"),
])
def test_invalid_amendments_are_refused_with_a_stable_code(override, code):
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(), "rev-osei", amend(**override), [])
    assert exc.value.status == 422 and exc.value.code == code


def test_patient_identifiers_in_a_decision_are_refused():
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(), "rev-osei",
                    DecisionInput("accept", "Patient MRN-448213 has the same question and the same answer."), [])
    assert exc.value.code == "PII_IN_DECISION"


def test_unknown_decision_is_refused():
    with pytest.raises(GovernanceError) as exc:
        plan_review(case(), "rev-osei", DecisionInput("delete", GOOD_RATIONALE), [])
    assert exc.value.code == "INVALID_DECISION"


def test_claim_moves_open_cases_to_in_review_and_second_claims_to_awaiting_second_review():
    assert plan_claim(case(status="open", assigned=None), "rev-osei", [], reviewer_is_eligible=True) == "in_review"
    first = [{"kind": "review", "decision": "accept"}]
    assert plan_claim(case(status="awaiting_second_review", assigned=None), "rev-patel", first,
                      reviewer_is_eligible=True) == "awaiting_second_review"


def test_claim_is_refused_for_ineligible_reviewers_and_for_taken_cases():
    with pytest.raises(GovernanceError) as exc:
        plan_claim(case(status="open", assigned=None), "rev-lin", [], reviewer_is_eligible=False)
    assert exc.value.code == "NOT_ELIGIBLE"
    with pytest.raises(GovernanceError) as exc:
        plan_claim(case(status="in_review", assigned="rev-osei"), "rev-lin", [], reviewer_is_eligible=True)
    assert exc.value.code == "NOT_CLAIMABLE"
