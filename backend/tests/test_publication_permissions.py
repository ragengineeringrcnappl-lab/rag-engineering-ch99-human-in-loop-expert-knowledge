"""Publication rules: reviewers cannot approve, owners must be the named owner, separation of duties,
dual approval, consent, and the rollback precondition."""

import pytest

from app.agents.publication_agent import approvals_state, check_approval, check_publishable, check_rollback
from app.errors import GovernanceError

CHANGE = {"change_id": "CHG-000001", "status": "pending_approval", "proposed_by": "rev-osei",
          "source_owner": "own-kim", "passage_key": "VLX-DOSE-LEAFLET", "product": "Veloxa"}
DECIDERS = {"rev-osei", "rev-okafor"}


def approve(approver_id, role, roles, change=CHANGE, deciders=DECIDERS):
    check_approval(change, approver_id=approver_id, approver_role=role, approver_roles=roles, case_deciders=deciders)


def test_the_named_source_owner_can_approve_as_owner():
    approve("own-kim", "source_owner", ["source_owner"])


def test_a_different_source_owner_cannot_approve_someone_elses_passage():
    with pytest.raises(GovernanceError) as exc:
        approve("own-lee", "source_owner", ["source_owner"])
    assert exc.value.status == 403 and exc.value.code == "NOT_SOURCE_OWNER"


def test_a_reviewer_cannot_approve_even_as_compliance():
    with pytest.raises(GovernanceError) as exc:
        approve("rev-lin", "compliance_approver", ["medical_reviewer"])
    assert exc.value.code == "ROLE_REQUIRED"


def test_a_reviewer_who_decided_on_the_case_cannot_approve_a_change_from_it():
    with pytest.raises(GovernanceError) as exc:
        approve("rev-okafor", "compliance_approver", ["compliance_approver", "medical_reviewer"])
    assert exc.value.status == 403 and exc.value.code == "SEPARATION_OF_DUTIES"


def test_the_proposer_cannot_approve_their_own_change():
    with pytest.raises(GovernanceError) as exc:
        approve("rev-osei", "compliance_approver", ["compliance_approver"], deciders=set())
    assert exc.value.code == "SEPARATION_OF_DUTIES"


def test_compliance_approver_outside_the_case_can_approve():
    approve("comp-diaz", "compliance_approver", ["compliance_approver"])


def test_approval_of_a_change_that_is_no_longer_pending_is_refused():
    closed = dict(CHANGE, status="published")
    with pytest.raises(GovernanceError) as exc:
        approve("comp-diaz", "compliance_approver", ["compliance_approver"], change=closed)
    assert exc.value.code == "CHANGE_NOT_PENDING"


def test_unknown_approver_role_is_refused():
    with pytest.raises(GovernanceError) as exc:
        approve("comp-diaz", "auditor", ["compliance_approver"])
    assert exc.value.code == "INVALID_APPROVER_ROLE"


def test_dual_approval_needs_both_roles():
    assert approvals_state([{"approver_role": "source_owner", "decision": "approve"}]) == "pending"
    both = [{"approver_role": "source_owner", "decision": "approve"},
            {"approver_role": "compliance_approver", "decision": "approve"}]
    assert approvals_state(both) == "approved"


def test_any_rejection_rejects_the_change():
    rejected = [{"approver_role": "source_owner", "decision": "approve"},
                {"approver_role": "compliance_approver", "decision": "reject"}]
    assert approvals_state(rejected) == "rejected"


def test_publish_requires_approved_status_both_approvals_and_reusable_consent():
    both = [{"approver_role": "source_owner", "decision": "approve"},
            {"approver_role": "compliance_approver", "decision": "approve"}]
    check_publishable(dict(CHANGE, status="approved"), both, consent="reusable")
    with pytest.raises(GovernanceError) as exc:
        check_publishable(dict(CHANGE, status="pending_approval"), both, consent="reusable")
    assert exc.value.code == "CHANGE_NOT_APPROVED"
    with pytest.raises(GovernanceError) as exc:
        check_publishable(dict(CHANGE, status="approved"), both[:1], consent="reusable")
    assert exc.value.code == "APPROVALS_INCOMPLETE"
    with pytest.raises(GovernanceError) as exc:
        check_publishable(dict(CHANGE, status="approved"), both, consent="case_only")
    assert exc.value.code == "CONSENT_REQUIRED"


def test_rollback_is_only_for_published_changes():
    check_rollback(dict(CHANGE, status="published"))
    with pytest.raises(GovernanceError) as exc:
        check_rollback(dict(CHANGE, status="approved"))
    assert exc.value.code == "NOT_PUBLISHED"
