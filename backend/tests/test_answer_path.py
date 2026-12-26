"""The answer LangGraph on the data plane: direct answers, review routing, fail-closed recovery, labels,
redaction before retrieval and the outcome of each trigger on the real fixture corpus."""

import asyncio
import json

import httpx
import pytest
from fastapi import HTTPException

from app.agents import answer_agent, identity_agent
from app.ingestion.chunking import chunk_text
from app.security.tokens import issue_token
from app.workflows.answer_graph import build_answer_graph, new_request_id
from tests.fakes import build_store, make_deps

SECRET = "unit-identity-secret-0123456789abcdef"


def token(sub="req-amara", roles=("medical_information_specialist",)):
    return f"Bearer {issue_token({'sub': sub, 'roles': list(roles)}, SECRET, 300)}"


def control_ok(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(201, json={"case_id": "CASE-000042"})
    return httpx.MockTransport(handler)


def control_down(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("control plane unreachable", request=request)


def run_ask(question, *, product=None, escalate=False, transport=None, authorization=None, store=None):
    store, embedder = (store, None) if store is not None else build_store()
    deps = make_deps(store)
    deps.control = httpx.AsyncClient(base_url="http://control", transport=transport or control_ok([]))
    graph = build_answer_graph(deps)
    state = asyncio.run(graph.ainvoke({
        "request_id": new_request_id(), "authorization": authorization or token(), "question": question,
        "product": product, "escalate": escalate, "top_k": 4,
    }))
    asyncio.run(deps.control.aclose())
    return state, deps


def test_a_clean_question_is_answered_directly_and_never_calls_the_control_plane():
    calls = []
    state, deps = run_ask("How should Veloxa tablets be stored?", product="Veloxa", transport=control_ok(calls))
    assert state["status"] == "answered"
    assert state["answer"] and "[1]" in state["answer"]
    assert state["review_status"] == answer_agent.REVIEW_AUTOMATED
    assert calls == []


def test_a_low_evidence_question_is_routed_and_the_answer_is_withheld():
    calls = []
    state, _ = run_ask("Does Pulmora interact with grapefruit juice?", product="Pulmora", transport=control_ok(calls))
    assert state["status"] == "pending_review"
    assert state["answer"] is None
    assert state["case_id"] == "CASE-000042"
    assert "LOW_CONFIDENCE" in state["assessment"]["triggers"]
    assert len(calls) == 1 and calls[0]["queue"] in {"low_confidence", "evidence_gap"}


def test_the_control_plane_outage_fails_closed_and_serves_no_answer():
    """Recovery: when the case cannot be recorded, the answer is withheld, not served unreviewed."""
    state, _ = run_ask("Can Veloxa be used in pregnancy?", product="Veloxa", transport=httpx.MockTransport(control_down))
    assert state["status"] == "review_unavailable"
    assert state["answer"] is None and state["case_id"] is None
    assert state["route_error"] == "ConnectError"


def test_a_high_risk_question_is_routed_even_when_the_evidence_looks_strong():
    calls = []
    state, _ = run_ask("Is Veloxa contraindicated in severe hepatic impairment?", product="Veloxa",
                       transport=control_ok(calls))
    assert state["status"] == "pending_review"
    assert calls[0]["risk_tier"] == "high" and calls[0]["required_reviews"] == 2


def test_an_escalated_question_goes_to_expert_review_even_when_answerable():
    calls = []
    state, _ = run_ask("How should Veloxa tablets be stored?", product="Veloxa", escalate=True,
                       transport=control_ok(calls))
    assert state["status"] == "pending_review"
    assert calls[0]["queue"] == "user_escalation" and calls[0]["priority"] == 1


def test_patient_identifiers_are_removed_before_retrieval_and_before_the_case_is_sent():
    calls = []
    state, _ = run_ask("Patient MRN-448213 takes Veloxa tablets. How should they be stored?", product="Veloxa",
                       transport=control_ok(calls))
    assert state["redacted_question"].count("[PATIENT-ID]") == 1
    assert "MRN-448213" not in state["redacted_question"]
    if calls:
        assert "MRN-448213" not in calls[0]["redacted_query"]


def test_a_missing_token_is_refused_before_any_work():
    with pytest.raises(HTTPException) as exc:
        identity_agent.verify_claims(None, SECRET)
    assert exc.value.status_code == 401


def test_a_token_signed_with_another_secret_is_refused():
    bad = f"Bearer {issue_token({'sub': 'req-amara', 'roles': []}, 'another-secret-entirely-0123456789', 300)}"
    with pytest.raises(HTTPException) as exc:
        identity_agent.verify_claims(bad, SECRET)
    assert exc.value.status_code == 401


def test_the_answer_label_is_synthetic_and_review_status_reflects_the_source():
    passages = [{"origin": "expert_correction"}, {"origin": "label"}]
    assert answer_agent.review_status_for(passages) == answer_agent.REVIEW_EXPERT
    assert answer_agent.review_status_for([{"origin": "label"}]) == answer_agent.REVIEW_AUTOMATED
    assert "SYNTHETIC" in answer_agent.SYNTHETIC_LABEL and "NOT MEDICAL ADVICE" in answer_agent.SYNTHETIC_LABEL


def test_the_extractive_answer_cites_the_numbered_source():
    from app.llm.answerer import ExtractiveAnswerer
    passages = [{"content": "The usual adult dose of Pulmora is two inhalations twice daily. Synthetic content.",
                 "heading": "Dosage"}]
    text = asyncio.run(ExtractiveAnswerer().answer("What is the usual adult dose of Pulmora?", passages, 200))
    assert text.endswith("[1]") and "two inhalations" in text


def test_chunking_keeps_long_sections_within_the_chunk_size():
    text = " ".join(["Store the tablets below 25 C in the original blister pack."] * 60)
    chunks = chunk_text(text)
    assert len(chunks) > 1
    assert all(len(c) <= 500 for c in chunks)
