"""Case intake: routing at creation, unrouted cases, PII handling, duplicate detection and its window."""

from datetime import datetime, timedelta, timezone

from app.agents.recurrence_agent import find_duplicate, recurrence_rate
from app.control_plane.intake import create_case
from tests.fakes import build_store, make_deps
from tests.helpers import actor, intake

NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)


def test_intake_routes_a_conflict_to_an_eligible_source_conflict_reviewer():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(queue="source_conflict", triggers=["SOURCE_CONFLICT"], product="Veloxa",
                                       keys=("VLX-DOSE-USPI", "VLX-DOSE-LEAFLET")),
                          actor=actor("data-plane", "service"))
    assert created.status == "in_review"
    assert created.assigned_reviewer == "rev-lin"  # lowest id among equal-load eligible reviewers
    assert any(line.startswith("rev-lin: chosen") for line in created.routing_log)
    assert store.cases[created.case_id]["queue"] == "source_conflict"


def test_intake_never_assigns_a_reviewer_with_a_conflict_of_interest():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(product="Pulmora", queue="source_conflict", triggers=["SOURCE_CONFLICT"],
                                       keys=("PLM-DOSE", "PLM-STORAGE")), actor=actor("data-plane", "service"))
    assert created.assigned_reviewer != "rev-lin"
    assert any("rev-lin: skipped (conflict of interest with Pulmora)" == line for line in created.routing_log)


def test_intake_leaves_the_case_open_when_nobody_is_eligible():
    store, embedder = build_store()
    for row in store._reviewer_rows.values():
        row["expertise"] = []
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(), actor=actor("data-plane", "service"))
    assert created.status == "open" and created.assigned_reviewer is None
    assert "no eligible reviewer: case stays in the queue" in created.routing_log


def test_intake_redacts_patient_identifiers_before_storing_the_query():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    created = create_case(deps, intake(query="Patient MRN-448213 takes Veloxa. Is it safe with food?"),
                          actor=actor("data-plane", "service"))
    stored = store.cases[created.case_id]
    assert "MRN-448213" not in stored["query_redacted"]
    assert stored["pii_redacted"] is True


def test_duplicate_cases_are_linked_to_the_earliest_matching_case():
    store, embedder = build_store()
    deps = make_deps(store, embedder)
    first = create_case(deps, intake(normalized="same-key"), actor=actor("data-plane", "service"))
    second = create_case(deps, intake(normalized="same-key"), actor=actor("data-plane", "service"))
    assert second.duplicate_of == first.case_id


def test_duplicate_detection_can_be_switched_off_by_a_feature_flag():
    store, embedder = build_store()
    deps = make_deps(store, embedder, duplicate_detection_enabled=False)
    create_case(deps, intake(normalized="same-key"), actor=actor("data-plane", "service"))
    second = create_case(deps, intake(normalized="same-key"), actor=actor("data-plane", "service"))
    assert second.duplicate_of is None


def test_duplicate_window_is_inclusive_at_the_horizon_and_excludes_older_cases():
    rows = [{"case_id": "CASE-OLD", "normalized_key": "k", "product": "Veloxa", "created_at": NOW - timedelta(days=91)},
            {"case_id": "CASE-EDGE", "normalized_key": "k", "product": "Veloxa", "created_at": NOW - timedelta(days=90)}]
    assert find_duplicate("k", "Veloxa", rows, now=NOW, window_days=90) == "CASE-EDGE"


def test_duplicates_must_match_the_product():
    rows = [{"case_id": "CASE-1", "normalized_key": "k", "product": "Nerolin", "created_at": NOW}]
    assert find_duplicate("k", "Veloxa", rows, now=NOW, window_days=90) is None


def test_recurrence_rate_handles_zero_cases():
    assert recurrence_rate(0, 0) == 0.0
    assert recurrence_rate(8, 2) == 0.25
