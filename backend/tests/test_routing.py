"""Queue routing: expertise, conflict of interest, requester exclusion, prior deciders, capacity and load."""

from app.agents.routing_agent import ReviewerView, choose_reviewer, ineligibility


def rv(rid, *, expertise=("high_risk",), conflicts=(), capacity=4, load=0, roles=("medical_reviewer",), active=True):
    return ReviewerView(reviewer_id=rid, roles=tuple(roles), expertise=tuple(expertise),
                        conflict_products=tuple(conflicts), capacity=capacity, load=load, active=active)


def test_least_loaded_eligible_reviewer_is_chosen():
    result = choose_reviewer([rv("rev-a", load=2), rv("rev-b", load=1)], role="medical_reviewer",
                             queue="high_risk", product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id == "rev-b"


def test_ties_break_on_reviewer_id_so_routing_is_deterministic():
    result = choose_reviewer([rv("rev-z"), rv("rev-a")], role="medical_reviewer",
                             queue="high_risk", product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id == "rev-a"


def test_reviewer_without_expertise_for_the_queue_is_skipped():
    result = choose_reviewer([rv("rev-a", expertise=("low_confidence",))], role="medical_reviewer",
                             queue="high_risk", product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id is None
    assert any("no expertise for queue high_risk" in line for line in result.log)


def test_conflict_of_interest_excludes_the_reviewer_for_that_product():
    reviewer = rv("rev-lin", expertise=("source_conflict",), conflicts=("Pulmora",))
    assert ineligibility(reviewer, role="medical_reviewer", queue="source_conflict", product="Pulmora",
                         requester_id="req-amara", prior_deciders=set()) == "conflict of interest with Pulmora"
    assert ineligibility(reviewer, role="medical_reviewer", queue="source_conflict", product="Veloxa",
                         requester_id="req-amara", prior_deciders=set()) is None


def test_requester_can_never_review_their_own_case():
    reviewer = rv("req-amara", roles=("medical_reviewer",))
    assert ineligibility(reviewer, role="medical_reviewer", queue="high_risk", product="Veloxa",
                         requester_id="req-amara", prior_deciders=set()) == "requester cannot review own case"


def test_second_review_must_come_from_a_different_reviewer():
    result = choose_reviewer([rv("rev-a"), rv("rev-b", load=3)], role="medical_reviewer", queue="high_risk",
                             product="Veloxa", requester_id="req-amara", prior_deciders={"rev-a"})
    assert result.reviewer_id == "rev-b"


def test_full_reviewer_is_at_capacity_and_skipped():
    result = choose_reviewer([rv("rev-a", capacity=2, load=2)], role="medical_reviewer", queue="high_risk",
                             product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id is None
    assert "at capacity" in result.log[0]


def test_inactive_reviewer_is_never_chosen():
    result = choose_reviewer([rv("rev-a", active=False)], role="medical_reviewer", queue="high_risk",
                             product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id is None


def test_no_eligible_reviewer_leaves_the_case_in_the_queue_with_a_log():
    result = choose_reviewer([], role="medical_reviewer", queue="high_risk", product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id is None
    assert result.log == ["no eligible reviewer: case stays in the queue"]


def test_adjudicator_role_is_routed_without_queue_expertise():
    adjudicator = rv("adj-morales", expertise=(), roles=("adjudicator",))
    result = choose_reviewer([adjudicator], role="adjudicator", queue=None, product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id == "adj-morales"


def test_a_reviewer_without_the_required_role_is_skipped():
    result = choose_reviewer([rv("rev-a", roles=("auditor",))], role="medical_reviewer", queue="high_risk",
                             product="Veloxa", requester_id="req-amara")
    assert result.reviewer_id is None
