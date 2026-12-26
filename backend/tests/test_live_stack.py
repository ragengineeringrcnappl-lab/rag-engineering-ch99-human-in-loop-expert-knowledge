"""End-to-end tests against the running compose stack. Skipped unless LIVE_STACK=1.

They use the real PostgreSQL database, both services and the seeded synthetic reviewers. Each test closes
the cases it opens, so the stack returns to its baseline and the tests can run again.
"""

import os
import uuid

import httpx
import pytest

LIVE = os.getenv("LIVE_STACK") == "1"
CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8116")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8117")
DATABASE_URL = os.getenv("DATABASE_URL")
TIMEOUT = 20

pytestmark = pytest.mark.skipif(not LIVE, reason="set LIVE_STACK=1 with the compose stack running")

GOOD = "The approved USPI statement is the authority for this adult dosing question."
CORRECTION = ("Adults: the maximum daily dose of Veloxa is 20 mg per day, as stated in the approved "
              "USPI section VLX-DOSE-USPI.")


def headers(user):
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"user_id": user}, timeout=TIMEOUT)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def ask(user, question, product=None, escalate=False):
    body = {"question": question, "escalate": escalate}
    if product:
        body["product"] = product
    return httpx.post(f"{DATA}/v1/ask", headers=headers(user), json=body, timeout=TIMEOUT)


def get_case(user, case_id):
    return httpx.get(f"{CONTROL}/v1/cases/{case_id}", headers=headers(user), timeout=TIMEOUT)


def decide(user, case_id, **body):
    return httpx.post(f"{CONTROL}/v1/cases/{case_id}/decisions", headers=headers(user), json=body, timeout=TIMEOUT)


def closing_decide(user, case_id, version):
    assert user, f"case {case_id} has no assigned reviewer to decide it"
    return decide(user, case_id, decision="accept", rationale=GOOD, expected_version=version)


def close_case(case_id):
    """Finishes every review the case needs (one, or two for high-risk and escalated cases), asserting each step."""
    for _ in range(3):
        case = case_owner(case_id)
        if case["status"] not in ("in_review", "awaiting_second_review"):
            return case["status"]
        assert case["assigned_reviewer"], f"case {case_id} is waiting but has no assigned reviewer"
        r = closing_decide(case["assigned_reviewer"], case_id, version=case["version"])
        assert r.status_code == 200, r.text
    raise AssertionError(f"case {case_id} did not close")


def routed(question, product, *, escalate=False):
    """Asks as a requester and checks that the answer was withheld and a case was opened."""
    r = ask("req-amara", question, product, escalate=escalate)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "pending_review" and body["answer"] is None and body["case_id"]
    return body, None


def case_owner(case_id):
    """The assigned reviewer, read through the control plane as an auditor (metadata for routing checks)."""
    rows = httpx.get(f"{CONTROL}/v1/cases", headers=headers("aud-park"), timeout=TIMEOUT).json()
    return next(r for r in rows if r["case_id"] == case_id)


# ---------- answer path ----------
def test_a_supported_question_is_answered_and_labelled_synthetic_with_evidence():
    r = ask("req-amara", "How should Veloxa tablets be stored?", "Veloxa")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "answered" and body["answer"]
    assert "SYNTHETIC" in body["label"] and "NOT MEDICAL ADVICE" in body["label"]
    assert body["review_status"] == "automated_unreviewed"
    assert body["evidence"] and body["evidence"][0]["passage_key"] == "VLX-STORAGE"


def test_a_conflict_is_withheld_routed_and_visible_only_to_the_assigned_reviewer():
    body, _ = routed("What is the maximum daily dose of Veloxa for adults?", "Veloxa")
    assert "SOURCE_CONFLICT" in body["triggers"]
    case = case_owner(body["case_id"])
    assert case["queue"] == "source_conflict" and case["assigned_reviewer"] in {"rev-lin", "rev-okafor", "rev-osei"}
    assert get_case(case["assigned_reviewer"], body["case_id"]).status_code == 200
    stranger = "rev-patel" if case["assigned_reviewer"] != "rev-patel" else "rev-okafor"
    assert get_case(stranger, body["case_id"]).status_code == 403
    assert close_case(body["case_id"]) == "closed_accepted"


def test_high_risk_questions_need_two_independent_reviewers_and_agreement_closes_the_case():
    body, _ = routed("Can Veloxa be used in pregnancy?", "Veloxa")
    first = case_owner(body["case_id"])
    assert first["risk_tier"] == "high" and first["queue"] == "high_risk" and first["required_reviews"] == 2
    r1 = closing_decide(first["assigned_reviewer"], body["case_id"], version=first["version"])
    assert r1.status_code == 200 and r1.json()["status"] == "awaiting_second_review", r1.text
    second = case_owner(body["case_id"])
    assert second["assigned_reviewer"] not in (None, first["assigned_reviewer"])
    r2 = closing_decide(second["assigned_reviewer"], body["case_id"], version=r1.json()["version"])
    assert r2.status_code == 200 and r2.json()["status"] == "closed_accepted", r2.text


def test_a_second_reviewer_who_disagrees_triggers_adjudication_and_the_medical_lead_decides():
    body, _ = routed("Is Nerolin safe for an infant?", "Nerolin")
    first = case_owner(body["case_id"])
    r1 = closing_decide(first["assigned_reviewer"], body["case_id"], version=first["version"])
    assert r1.status_code == 200, r1.text
    second = case_owner(body["case_id"])
    r2 = decide(second["assigned_reviewer"], body["case_id"], decision="reject",
                rationale="The statement needs specialist review before any paediatric wording.",
                expected_version=r1.json()["version"])
    assert r2.json()["status"] == "awaiting_adjudication", r2.text
    case = httpx.get(f"{CONTROL}/v1/cases/{body['case_id']}", headers=headers("adj-morales"), timeout=TIMEOUT).json()
    assert case["final_decision"] is None  # no last-write-wins: the case is not final yet
    lead = httpx.post(f"{CONTROL}/v1/cases/{body['case_id']}/adjudications", headers=headers(second["assigned_reviewer"]),
                      json={"decision": "accept", "rationale": "Medical lead: the SmPC contraindication stands.",
                            "expected_version": r2.json()["version"]}, timeout=TIMEOUT)
    assert lead.status_code == 403  # the reviewers cannot adjudicate their own case
    final = httpx.post(f"{CONTROL}/v1/cases/{body['case_id']}/adjudications", headers=headers("adj-morales"),
                       json={"decision": "accept", "rationale": "Medical lead: the SmPC contraindication stands.",
                             "expected_version": r2.json()["version"]}, timeout=TIMEOUT)
    assert final.status_code == 200 and final.json()["status"] == "closed_accepted", final.text


# ---------- reviewer permissions and separation of duties ----------
def test_requesters_have_no_queue_and_reviewers_cannot_approve_or_publish():
    assert httpx.get(f"{CONTROL}/v1/cases", headers=headers("req-amara"), timeout=TIMEOUT).status_code == 403
    assert httpx.post(f"{CONTROL}/v1/changes/CHG-000001/publish", headers=headers("rev-okafor"),
                      timeout=TIMEOUT).status_code == 403
    assert httpx.post(f"{CONTROL}/v1/changes/CHG-000001/approvals", headers=headers("rev-okafor"),
                      json={"approver_role": "compliance_approver", "decision": "approve"},
                      timeout=TIMEOUT).status_code in (403, 404)


def test_a_decision_needs_assignment_a_current_version_and_no_patient_identifiers():
    body, _ = routed("What is the maximum daily dose of Veloxa for adults?", "Veloxa")
    case = case_owner(body["case_id"])
    other = "rev-osei" if case["assigned_reviewer"] != "rev-osei" else "rev-okafor"
    assert decide(other, body["case_id"], decision="accept", rationale=GOOD,
                  expected_version=case["version"]).status_code == 403
    stale = decide(case["assigned_reviewer"], body["case_id"], decision="accept", rationale=GOOD,
                   expected_version=case["version"] + 99)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "VERSION_CONFLICT"
    pii = decide(case["assigned_reviewer"], body["case_id"], decision="accept",
                 rationale="Patient MRN-448213 has the same question as this case.", expected_version=case["version"])
    assert pii.status_code == 422 and pii.json()["detail"]["code"] == "PII_IN_DECISION"
    assert close_case(body["case_id"]) == "closed_accepted"


def test_patient_identifiers_are_removed_before_the_case_reaches_the_queue():
    r = ask("req-ben", "Patient MRN-448213 takes Pulmora. Is the usual adult dose right?", "Pulmora", escalate=True)
    assert r.status_code == 202
    body = r.json()
    case = case_owner(body["case_id"])
    assert case["pii_redacted"] is True
    assert close_case(body["case_id"]) == "closed_accepted"


def test_repeated_questions_are_linked_as_duplicates():
    # A fresh nonce keeps this question from matching cases left by earlier runs of the suite.
    question = f"Explain the escalation for a Pulmora storage handling check ref {uuid.uuid4().hex[:8]}"
    first = ask("req-amara", question, "Pulmora", escalate=True)
    second = ask("req-amara", question, "Pulmora", escalate=True)
    assert first.status_code == 202 and second.status_code == 202
    dup = case_owner(second.json()["case_id"])
    assert dup["duplicate_of"] == first.json()["case_id"]
    for body in (first.json(), second.json()):
        assert close_case(body["case_id"]) == "closed_accepted"


# ---------- publication: feedback loop, gate and rollback ----------
def test_a_reviewed_correction_is_approved_published_then_withdrawn_by_rollback():
    body, _ = routed("What is the maximum daily dose of Veloxa for adults?", "Veloxa")
    case = case_owner(body["case_id"])
    reviewer = case["assigned_reviewer"]
    amend = decide(reviewer, body["case_id"], decision="amend", rationale=GOOD, correction=CORRECTION,
                   claim_value="20 mg per day", source_reference="VLX-DOSE-LEAFLET", consent_scope="reusable",
                   expected_version=case["version"])
    assert amend.status_code == 200, amend.text
    change_id = amend.json()["change_id"]
    assert change_id and amend.json()["status"] == "publication_pending"

    assert httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers(reviewer),
                      json={"approver_role": "source_owner", "decision": "approve"}, timeout=TIMEOUT).status_code == 403
    assert httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("own-lee"),
                      json={"approver_role": "source_owner", "decision": "approve"}, timeout=TIMEOUT).status_code == 403
    assert httpx.post(f"{CONTROL}/v1/changes/{change_id}/publish", headers=headers("admin-chen"),
                      timeout=TIMEOUT).status_code == 409  # not approved yet
    listed = httpx.get(f"{CONTROL}/v1/changes", headers=headers("comp-diaz"), timeout=TIMEOUT)
    assert listed.status_code == 200 and any(c["change_id"] == change_id for c in listed.json())

    owner = httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("own-kim"),
                       json={"approver_role": "source_owner", "decision": "approve", "rationale": "Matches USPI."},
                       timeout=TIMEOUT)
    assert owner.status_code == 200 and owner.json()["status"] == "pending_approval"
    compliance = httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("comp-diaz"),
                            json={"approver_role": "compliance_approver", "decision": "approve",
                                  "rationale": "Within approved claims."}, timeout=TIMEOUT)
    assert compliance.json()["status"] == "approved"

    published = httpx.post(f"{CONTROL}/v1/changes/{change_id}/publish", headers=headers("admin-chen"), timeout=TIMEOUT)
    assert published.status_code == 200, published.text
    assert published.json()["gate"]["passed"] is True and published.json()["evaluation_ref"].startswith("EVAL-")

    passages = httpx.get(f"{CONTROL}/v1/passages", params={"product": "Veloxa", "status": "active"},
                         headers=headers("aud-park"), timeout=TIMEOUT).json()
    leaflet = [p for p in passages if p["passage_key"] == "VLX-DOSE-LEAFLET"]
    assert leaflet and leaflet[0]["origin"] == "expert_correction" and leaflet[0]["change_id"] == change_id

    after = ask("req-amara", "How much Veloxa is the maximum daily dose for adults?", "Veloxa")
    assert after.status_code == 200, after.text
    assert any(e["origin"] == "expert_correction" for e in after.json()["evidence"])

    rolled = httpx.post(f"{CONTROL}/v1/changes/{change_id}/rollback", headers=headers("comp-diaz"),
                        json={"reason": "Test rollback: withdrawn to restore the baseline."}, timeout=TIMEOUT)
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["restored_version"] == 1
    passages = httpx.get(f"{CONTROL}/v1/passages", params={"product": "Veloxa", "status": "active"},
                         headers=headers("aud-park"), timeout=TIMEOUT).json()
    assert [p["version"] for p in passages if p["passage_key"] == "VLX-DOSE-LEAFLET"] == [1]
    assert not any(p["change_id"] == change_id for p in passages)
    withdrawn = ask("req-amara", "How much Veloxa is the maximum daily dose for adults?", "Veloxa")
    assert withdrawn.status_code == 202  # the conflict is back, so the answer is routed again
    assert close_case(withdrawn.json()["case_id"]) == "closed_accepted"


def test_the_evaluation_gate_refuses_a_correction_that_does_not_answer_the_case():
    body, _ = routed("Does Pulmora interact with grapefruit juice?", "Pulmora")
    case = case_owner(body["case_id"])
    amend = decide(case["assigned_reviewer"], body["case_id"], decision="amend", rationale=GOOD,
                   correction="Pulmora canisters must be shipped frozen in dry ice to protect the propellant.",
                   claim_value="frozen shipping", source_reference="PLM-STORAGE", consent_scope="reusable",
                   expected_version=case["version"])
    assert amend.status_code == 200, amend.text
    change_id = amend.json()["change_id"]
    httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("own-kim"),
               json={"approver_role": "source_owner", "decision": "approve"}, timeout=TIMEOUT)
    httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("comp-diaz"),
               json={"approver_role": "compliance_approver", "decision": "approve"}, timeout=TIMEOUT)
    refused = httpx.post(f"{CONTROL}/v1/changes/{change_id}/publish", headers=headers("admin-chen"), timeout=TIMEOUT)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "EVAL_GATE_FAILED"
    change = httpx.get(f"{CONTROL}/v1/changes/{change_id}", headers=headers("aud-park"), timeout=TIMEOUT).json()
    assert change["status"] == "eval_failed"
    rejected = httpx.post(f"{CONTROL}/v1/changes/{change_id}/approvals", headers=headers("comp-diaz"),
                          json={"approver_role": "compliance_approver", "decision": "reject"}, timeout=TIMEOUT)
    assert rejected.status_code == 409  # approval already recorded for this role
    # The case stays closed as publication_pending; the failed change is kept as evidence.


# ---------- governance views ----------
def test_auditors_see_metrics_reviewers_and_append_only_audit_events():
    metrics = httpx.get(f"{CONTROL}/v1/metrics", headers=headers("aud-park"), timeout=TIMEOUT)
    assert metrics.status_code == 200
    body = metrics.json()
    for key in ("total", "time_to_first_review_s", "acceptance_rate", "inter_reviewer_agreement",
                "duplicates", "queues", "changes_by_status"):
        assert key in body
    reviewers = httpx.get(f"{CONTROL}/v1/reviewers", headers=headers("aud-park"), timeout=TIMEOUT).json()
    assert {r["reviewer_id"] for r in reviewers} >= {"rev-okafor", "rev-lin", "rev-osei", "rev-patel", "adj-morales"}
    events = httpx.get(f"{CONTROL}/v1/audit/events?limit=50", headers=headers("aud-park"), timeout=TIMEOUT).json()
    assert events and all(e["question_sha256"] is None or len(e["question_sha256"]) == 64 for e in events)


@pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is needed to test the trigger directly")
def test_the_database_refuses_updates_and_deletes_on_the_audit_trail():
    import psycopg
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE audit.events SET outcome = 'tampered' WHERE id = (SELECT min(id) FROM audit.events)")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("DELETE FROM review.decisions")


def test_both_services_publish_openapi_with_docs_and_summaries():
    for base in (CONTROL, DATA):
        assert httpx.get(f"{base}/docs", timeout=TIMEOUT).status_code == 200
        spec = httpx.get(f"{base}/openapi.json", timeout=TIMEOUT).json()
        for path, methods in spec["paths"].items():
            for method, operation in methods.items():
                assert operation.get("summary"), f"{base}{path} {method} has no summary"
