"""Publication lifecycle against the in-memory store: unapproved corrections never reach the index,
approval, evaluation gate, publish, re-index and rollback (withdrawn text is no longer retrievable)."""

import pytest

from app.agents.review_agent import DecisionInput
from app.control_plane.intake import create_case
from app.control_plane.publication import approve, publish, rollback
from app.errors import GovernanceError
from app.llm.embeddings import vector_literal
from app.workflows.review_graph import run_review
from tests.fakes import build_store, make_deps
from tests.helpers import actor, intake

QUESTION = "What is the maximum daily dose of Veloxa for adults?"
ADMIN = {"sub": "admin-chen", "roles": ["platform_admin"]}
COMPLIANCE = {"sub": "comp-diaz", "roles": ["compliance_approver"]}
OWNER = {"sub": "own-kim", "roles": ["source_owner"]}
AMEND = DecisionInput(decision="amend", rationale="The USPI is the approved source for this statement.",
                      correction="Adults: the maximum daily dose of Veloxa is 20 mg per day.",
                      claim_value="20 mg per day", source_reference="VLX-DOSE-USPI", consent_scope="reusable")


@pytest.fixture
def world():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(product="Veloxa", queue="source_conflict", triggers=["SOURCE_CONFLICT"],
                                       query=QUESTION, keys=("VLX-DOSE-USPI", "VLX-DOSE-LEAFLET")),
                          actor=actor("data-plane", "service"))
    with store.tx() as conn:
        result = run_review(deps, conn, mode="review", case_id=created.case_id,
                            reviewer={"sub": created.assigned_reviewer, "roles": ["medical_reviewer"]},
                            inp=AMEND, expected_version=1, request_id="t")
    return SimpleNamespaceWorld(store, embedder, deps, created.case_id, result["change_id"])


class SimpleNamespaceWorld:
    def __init__(self, store, embedder, deps, case_id, change_id):
        self.store, self.embedder, self.deps, self.case_id, self.change_id = store, embedder, deps, case_id, change_id


def active_versions(store, key):
    return sorted({(r["version"], r["origin"]) for r in store.passages_of(key) if r["status"] == "active"})


def retrievable_text(world, question=QUESTION):
    literal = vector_literal(world.embedder.embed_query(question))
    return [r["content"] for r in world.store.search(literal, "Veloxa", 6)]


def test_an_unapproved_correction_never_enters_the_index(world):
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(1, "label")]
    assert not any("20 mg per day" in t and "expert-corrected" in t.lower() for t in retrievable_text(world))
    assert world.store.changes[world.change_id]["status"] == "pending_approval"


def test_publishing_before_both_approvals_is_refused(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    with pytest.raises(GovernanceError) as exc:
        publish(world.deps, world.change_id, actor=ADMIN)
    assert exc.value.code == "CHANGE_NOT_APPROVED"
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(1, "label")]


def test_dual_approval_then_publish_supersedes_the_old_version_and_reindexes(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
            decision="approve", rationale="ok")
    assert world.store.changes[world.change_id]["status"] == "approved"
    result = publish(world.deps, world.change_id, actor=ADMIN)
    assert result["status"] == "published" and result["gate"]["passed"] is True
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(2, "expert_correction")]
    assert result["index_version"] == world.store.index_version()
    assert result["evaluation_ref"].startswith(f"EVAL-{world.change_id}-")
    assert world.store.cases[world.case_id]["status"] == "published"
    assert any("20 mg per day" in t for t in retrievable_text(world))


def test_a_rejected_change_never_becomes_retrievable(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    result = approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
                     decision="reject", rationale="The wording overreaches the approved claim.")
    assert result["status"] == "rejected"
    assert world.store.cases[world.case_id]["status"] == "withdrawn"
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(1, "label")]
    with pytest.raises(GovernanceError):
        publish(world.deps, world.change_id, actor=ADMIN)


def test_rollback_withdraws_the_correction_restores_the_previous_version_and_reindexes(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
            decision="approve", rationale="ok")
    published = publish(world.deps, world.change_id, actor=ADMIN)
    result = rollback(world.deps, world.change_id, actor=COMPLIANCE,
                      reason="Withdrawn after a safety review of the wording.")
    assert result["status"] == "rolled_back" and result["restored_version"] == 1
    assert result["index_version"] > published["index_version"]
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(1, "label")]
    assert not any("20 mg per day" in t and "expert" in t.lower() for t in retrievable_text(world))
    assert world.store.cases[world.case_id]["status"] == "withdrawn"


def test_rollback_is_refused_for_a_change_that_was_never_published(world):
    with pytest.raises(GovernanceError) as exc:
        rollback(world.deps, world.change_id, actor=COMPLIANCE, reason="Not yet published, so nothing to roll back.")
    assert exc.value.code == "NOT_PUBLISHED"


def test_a_failed_evaluation_gate_blocks_publication_and_is_recorded(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
            decision="approve", rationale="ok")
    # Corrupt the candidate so it no longer matches the question: the gate must refuse it.
    world.store.changes[world.change_id]["new_content"] = "Unrelated text about cold chain logistics for freight."
    with pytest.raises(GovernanceError) as exc:
        publish(world.deps, world.change_id, actor=ADMIN)
    assert exc.value.code == "EVAL_GATE_FAILED"
    assert world.store.changes[world.change_id]["status"] == "eval_failed"
    assert active_versions(world.store, "VLX-DOSE-USPI") == [(1, "label")]


def test_publishing_twice_is_refused(world):
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
            decision="approve", rationale="ok")
    publish(world.deps, world.change_id, actor=ADMIN)
    with pytest.raises(GovernanceError) as exc:
        publish(world.deps, world.change_id, actor=ADMIN)
    assert exc.value.code == "CHANGE_NOT_APPROVED"


def test_the_gate_can_be_disabled_by_a_feature_flag_for_comparison(world):
    world.deps.flags["eval_gate_enabled"] = False
    world.store.changes[world.change_id]["new_content"] = "Unrelated text about cold chain logistics for freight."
    approve(world.deps, world.change_id, actor=OWNER, approver_role="source_owner", decision="approve", rationale="ok")
    approve(world.deps, world.change_id, actor=COMPLIANCE, approver_role="compliance_approver",
            decision="approve", rationale="ok")
    result = publish(world.deps, world.change_id, actor=ADMIN)
    assert result["gate"]["skipped"] is True
