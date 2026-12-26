"""HTTP role guards, exercised through the real FastAPI routes with the in-memory store.

The lifespan (database and settings) is not started: the test sets app.state directly, so these tests need
no PostgreSQL. Live behaviour is covered by test_live_stack.py.
"""

import pytest
from fastapi.testclient import TestClient

from app.control_plane import api as control_api
from app.control_plane.directory import load_identities
from tests.fakes import FIXTURES, FakeAudit, build_store, make_deps
from tests.helpers import actor  # noqa: F401  (keeps helpers importable in this module)

IDENTITIES = load_identities(str(FIXTURES / "identities.json"))


@pytest.fixture
def client():
    store, embedder = build_store()
    deps = make_deps(store, embedder, audit=FakeAudit())
    control_api.app.state.deps = deps
    control_api.app.state.identities = IDENTITIES
    return TestClient(control_api.app), deps


def token_for(client, user):
    response = client.post("/v1/auth/login", json={"user_id": user})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_login_is_refused_for_unknown_identities(client):
    test_client, _ = client
    assert test_client.post("/v1/auth/login", json={"user_id": "nobody"}).status_code == 404


def test_requests_without_a_token_get_401(client):
    test_client, _ = client
    assert test_client.get("/v1/cases").status_code == 401


def test_a_requester_has_no_review_queue(client):
    test_client, _ = client
    response = test_client.get("/v1/cases", headers=token_for(test_client, "req-amara"))
    assert response.status_code == 403


def test_only_platform_admin_or_auditor_can_see_the_reviewer_directory(client):
    test_client, _ = client
    assert test_client.get("/v1/reviewers", headers=token_for(test_client, "rev-okafor")).status_code == 403
    assert test_client.get("/v1/reviewers", headers=token_for(test_client, "aud-park")).status_code == 200


def test_reviewers_cannot_publish_or_roll_back(client):
    test_client, _ = client
    reviewer = token_for(test_client, "rev-okafor")
    assert test_client.post("/v1/changes/CHG-000001/publish", headers=reviewer).status_code == 403
    assert test_client.post("/v1/changes/CHG-000001/rollback", headers=reviewer,
                            json={"reason": "reviewer attempting a rollback"}).status_code == 403


def test_reviewers_cannot_read_the_audit_trail_or_the_metrics(client):
    test_client, _ = client
    reviewer = token_for(test_client, "rev-okafor")
    assert test_client.get("/v1/audit/events", headers=reviewer).status_code == 403
    assert test_client.get("/v1/metrics", headers=reviewer).status_code == 403


def test_the_internal_intake_refuses_wrong_service_credentials(client):
    test_client, _ = client
    body = {"workflow_id": "w", "requester_id": "req-amara", "product": "Veloxa", "redacted_query": "storage?",
            "question_sha256": "0" * 64, "normalized_key": "k", "draft_answer": "d", "evidence": [],
            "evidence_keys": [], "uncertainty_reason": "u", "triggers": ["LOW_CONFIDENCE"], "risk_tier": "low",
            "queue": "low_confidence", "priority": 3, "required_reviews": 1}
    assert test_client.post("/v1/internal/cases", json=body,
                            headers={"X-Service-Identity": "data-plane", "X-Service-Key": "wrong"}).status_code == 401


def test_a_reviewer_cannot_open_a_case_assigned_to_someone_else(client):
    test_client, deps = client
    from tests.helpers import intake
    from app.control_plane.intake import create_case
    created = create_case(deps, intake(queue="low_confidence", triggers=["LOW_CONFIDENCE"]),
                          actor=actor("data-plane", "service"))
    owner = created.assigned_reviewer
    other = "rev-osei" if owner != "rev-osei" else "rev-okafor"
    assert test_client.get(f"/v1/cases/{created.case_id}", headers=token_for(test_client, owner)).status_code == 200
    assert test_client.get(f"/v1/cases/{created.case_id}", headers=token_for(test_client, other)).status_code == 403


def test_a_reviewer_can_only_see_queues_they_are_expert_in(client):
    test_client, deps = client
    from tests.helpers import intake
    from app.control_plane.intake import create_case
    create_case(deps, intake(queue="high_risk", triggers=["HIGH_RISK_TOPIC"], risk="high", priority=1, required=2),
                actor=actor("data-plane", "service"))
    lin = test_client.get("/v1/cases", headers=token_for(test_client, "rev-lin"))
    assert lin.status_code == 200
    assert all(row["queue"] != "high_risk" for row in lin.json())


def test_the_review_policy_is_published_for_auditors_and_reviewers(client):
    test_client, _ = client
    body = test_client.get("/v1/review-policy", headers=token_for(test_client, "rev-okafor")).json()
    assert set(body["triggers"]) == {"HIGH_RISK_TOPIC", "USER_ESCALATION", "SOURCE_CONFLICT",
                                     "EVIDENCE_INSUFFICIENT", "LOW_CONFIDENCE"}
    assert body["reviews_required"]["high_risk"] == 2


def test_openapi_documents_every_control_endpoint_with_a_summary(client):
    spec = control_api.app.openapi()
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            assert operation.get("summary"), f"{method} {path} has no summary"
            assert operation.get("tags"), f"{method} {path} has no tag"
