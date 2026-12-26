"""The review LangGraph workflow against the in-memory store: routing, consent, optimistic locking,
duplicate protection and atomic rollback when a later step fails (recovery)."""

import pytest

from app.agents.review_agent import DecisionInput
from app.control_plane.intake import create_case
from app.errors import GovernanceError
from app.workflows.review_graph import run_review
from tests.fakes import build_store, make_deps
from tests.helpers import actor, intake

GOOD = "The USPI is the approved source for the adult maximum daily dose."
AMEND = DecisionInput(decision="amend", rationale=GOOD,
                      correction="Adults: the maximum daily dose of Veloxa is 20 mg per day.",
                      claim_value="20 mg per day", source_reference="VLX-DOSE-USPI", consent_scope="reusable")
REVIEWER = lambda sub: {"sub": sub, "roles": ["medical_reviewer"]}  # noqa: E731


def conflict_case(store, deps):
    created = create_case(deps, intake(product="Veloxa", queue="source_conflict", triggers=["SOURCE_CONFLICT"],
                                       keys=("VLX-DOSE-USPI", "VLX-DOSE-LEAFLET")),
                          actor=actor("data-plane", "service"))
    return created


def decide(deps, store, case_id, sub, inp, version=None, mode="review"):
    with store.tx() as conn:
        return run_review(deps, conn, mode=mode, case_id=case_id, reviewer=REVIEWER(sub) if mode == "review"
                          else {"sub": sub, "roles": ["adjudicator"]}, inp=inp,
                          expected_version=version, request_id="t-1")


def test_amendment_creates_a_pending_publication_change_linked_to_the_case():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    result = decide(deps, store, created.case_id, created.assigned_reviewer, AMEND, version=1)
    assert result["status"] == "publication_pending"
    change = store.changes[result["change_id"]]
    assert change["passage_key"] == "VLX-DOSE-USPI" and change["status"] == "pending_approval"
    assert change["source_owner"] == "own-kim" and change["new_version"] == 2
    assert store.cases[created.case_id]["final_consent"] == "reusable"


def test_stale_version_is_refused_and_nothing_is_written():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    before = (len(store._decision_rows), len(store.changes), dict(store.cases[created.case_id]))
    with pytest.raises(GovernanceError) as exc:
        decide(deps, store, created.case_id, created.assigned_reviewer, AMEND, version=99)
    assert exc.value.status == 409 and exc.value.code == "VERSION_CONFLICT"
    assert (len(store._decision_rows), len(store.changes), store.cases[created.case_id]) == \
        (before[0], before[1], before[2])


def test_failure_after_the_decision_is_written_rolls_the_whole_decision_back(monkeypatch):
    """Recovery: if the publication change cannot be written, the decision and the case update are undone too."""
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    version_before = store.cases[created.case_id]["version"]

    def broken_insert(conn, row):
        raise RuntimeError("simulated database failure while writing the change")

    monkeypatch.setattr(store, "insert_change", broken_insert)
    with pytest.raises(RuntimeError):
        decide(deps, store, created.case_id, created.assigned_reviewer, AMEND, version=1)
    assert store._decision_rows == []
    assert store.cases[created.case_id]["version"] == version_before
    assert store.cases[created.case_id]["status"] == "in_review"


def test_a_reviewer_who_is_not_assigned_cannot_decide_even_with_the_right_role():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    other = "rev-osei" if created.assigned_reviewer != "rev-osei" else "rev-okafor"
    with pytest.raises(GovernanceError) as exc:
        decide(deps, store, created.case_id, other,
               DecisionInput(decision="accept", rationale=GOOD), version=1)
    assert exc.value.code == "NOT_ASSIGNED"


def test_a_requester_without_the_reviewer_role_is_refused_by_the_graph():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    with store.tx() as conn:
        with pytest.raises(GovernanceError) as exc:
            run_review(deps, conn, mode="review", case_id=created.case_id,
                       reviewer={"sub": created.assigned_reviewer, "roles": ["medical_information_specialist"]},
                       inp=DecisionInput(decision="accept", rationale=GOOD), expected_version=1, request_id="t")
    assert exc.value.code == "ROLE_REQUIRED"


def test_two_review_case_goes_to_the_second_reviewer_and_disagreement_needs_adjudication():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(product="Pulmora", queue="high_risk", triggers=["HIGH_RISK_TOPIC"],
                                       risk="high", priority=1, required=2, keys=("PLM-PEDS",),
                                       query="Is Pulmora safe for children under two?"),
                          actor=actor("data-plane", "service"))
    first = decide(deps, store, created.case_id, created.assigned_reviewer,
                   DecisionInput(decision="accept", rationale=GOOD), version=1)
    assert first["status"] == "awaiting_second_review"
    second_reviewer = store.cases[created.case_id]["assigned_reviewer"]
    assert second_reviewer != created.assigned_reviewer  # rerouted to another eligible reviewer
    second = decide(deps, store, created.case_id, second_reviewer,
                    DecisionInput(decision="reject", rationale="The leaflet says the product is not studied under 4."),
                    version=first["version"])
    assert second["status"] == "awaiting_adjudication"
    assert store.cases[created.case_id]["final_decision"] is None


def test_adjudicator_closes_a_disagreement_and_only_then_is_the_case_final():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(product="Pulmora", queue="high_risk", triggers=["HIGH_RISK_TOPIC"],
                                       risk="high", priority=1, required=2, keys=("PLM-PEDS",)),
                          actor=actor("data-plane", "service"))
    first = decide(deps, store, created.case_id, created.assigned_reviewer,
                   DecisionInput(decision="accept", rationale=GOOD), version=1)
    second = decide(deps, store, created.case_id, store.cases[created.case_id]["assigned_reviewer"],
                    DecisionInput(decision="reject", rationale="The leaflet says the product is not studied under 4."),
                    version=first["version"])
    final = decide(deps, store, created.case_id, "adj-morales",
                   DecisionInput(decision="accept", rationale="Medical lead: the SmPC statement stands as written."),
                   version=second["version"], mode="adjudication")
    assert final["status"] == "closed_accepted"
    assert store.cases[created.case_id]["final_decision"] == "accept"


def test_the_same_reviewer_cannot_decide_twice_on_a_two_review_case():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(product="Pulmora", queue="high_risk", triggers=["HIGH_RISK_TOPIC"],
                                       risk="high", priority=1, required=2, keys=("PLM-PEDS",)),
                          actor=actor("data-plane", "service"))
    first = decide(deps, store, created.case_id, created.assigned_reviewer,
                   DecisionInput(decision="accept", rationale=GOOD), version=1)
    store.cases[created.case_id]["status"] = "awaiting_second_review"
    store.cases[created.case_id]["assigned_reviewer"] = created.assigned_reviewer  # stale assignment, as if not rerouted
    with pytest.raises(GovernanceError) as exc:
        decide(deps, store, created.case_id, created.assigned_reviewer,
               DecisionInput(decision="accept", rationale=GOOD), version=first["version"])
    assert exc.value.code == "DUPLICATE_DECISION"


def test_a_recorded_decision_is_visible_in_the_case_history():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = conflict_case(store, deps)
    decide(deps, store, created.case_id, created.assigned_reviewer,
           DecisionInput(decision="reject", rationale=GOOD), version=1)
    assert len(store.decisions(created.case_id)) == 1
    assert store.decisions(created.case_id)[0]["decision"] == "reject"
