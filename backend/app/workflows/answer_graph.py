"""LangGraph workflow for one question on the data plane (the answer path):

    identity -> privacy -> retrieve -> assess --(no trigger)--> answer --> audit
                                        |
                                        +--(any trigger)--> route_to_review --> audit

route_to_review calls the control plane to create a review case. If the control plane cannot record
the case, the answer is withheld and the status is review_unavailable. The system fails closed and
never serves an unreviewed answer that should have been reviewed.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, StateGraph

from app.agents import answer_agent, audit_agent, evidence_agent, identity_agent, privacy_agent, retrieval_agent
from app.runtime import Deps


class AnswerState(TypedDict, total=False):
    request_id: str
    authorization: str | None
    question: str
    product: str | None
    escalate: bool
    top_k: int
    actor: dict[str, Any]
    redacted_question: str
    pii_kinds: list[str]
    passages: list[dict[str, Any]]
    assessment: dict[str, Any]
    status: str
    answer: str | None
    review_status: str
    case_id: str | None
    route_error: str | None


def build_answer_graph(deps: Deps):
    async def identity(state: AnswerState) -> dict:
        claims = identity_agent.verify_claims(state["authorization"], deps.settings.identity_secret)
        return {"actor": claims}

    async def privacy(state: AnswerState) -> dict:
        result = privacy_agent.redact(state["question"])
        return {"redacted_question": result.text, "pii_kinds": result.kinds}

    async def retrieve(state: AnswerState) -> dict:
        passages = retrieval_agent.retrieve(
            deps.store, deps.embedder, state["redacted_question"], state.get("product"), state["top_k"]
        )
        return {"passages": passages}

    async def assess(state: AnswerState) -> dict:
        result = evidence_agent.assess(
            state["redacted_question"], state["passages"], escalated=state.get("escalate", False),
            thresholds=deps.thresholds,
        )
        return {"assessment": asdict(result)}

    def after_assess(state: AnswerState) -> str:
        return "route" if state["assessment"]["triggers"] else "answer"

    async def answer(state: AnswerState) -> dict:
        draft = await answer_agent.draft(deps.answerer, state["redacted_question"], state["passages"], 220)
        return {"status": "answered", "answer": draft, "review_status": answer_agent.review_status_for(state["passages"])}

    async def route(state: AnswerState) -> dict:
        assessment = state["assessment"]
        passages = state["passages"]
        payload = {
            "workflow_id": f"ask-{state['request_id']}",
            "requester_id": state["actor"]["sub"],
            "product": state.get("product") or (passages[0]["product"] if passages else None),
            "redacted_query": state["redacted_question"],
            "question_sha256": privacy_agent.question_hash(state["question"]),
            "normalized_key": privacy_agent.normalized_key(state["redacted_question"], state.get("product")),
            "draft_answer": await answer_agent.draft(deps.answerer, state["redacted_question"], passages, 220),
            "evidence": [_evidence_snapshot(p) for p in passages],
            "evidence_keys": [f"{p['passage_key']}" for p in passages],
            "uncertainty_reason": assessment["uncertainty_reason"],
            "triggers": assessment["triggers"],
            "risk_tier": assessment["risk_tier"],
            "queue": assessment["queue"],
            "priority": assessment["priority"],
            "required_reviews": assessment["required_reviews"],
            "pii_redacted": bool(state.get("pii_kinds")),
        }
        try:
            response = await deps.control.post(
                "/v1/internal/cases",
                json=payload,
                headers={"X-Service-Identity": deps.settings.service_name, "X-Service-Key": deps.settings.service_secret},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return {"status": "review_unavailable", "answer": None, "case_id": None,
                    "review_status": answer_agent.REVIEW_PENDING, "route_error": type(exc).__name__}
        return {"status": "pending_review", "answer": None, "case_id": response.json()["case_id"],
                "review_status": answer_agent.REVIEW_PENDING}

    async def audit(state: AnswerState) -> dict:
        assessment = state.get("assessment", {})
        audit_agent.record(
            deps.audit,
            service=deps.settings.service_name,
            action="ask",
            resource=f"product:{state.get('product') or 'all'}",
            outcome=state.get("status", "unknown"),
            actor=state.get("actor"),
            request_id=state["request_id"],
            reason_code=",".join(assessment.get("triggers", [])) or "NO_TRIGGER",
            question=state["question"],
            detail={"case_id": state.get("case_id"), "passages": [p["passage_key"] for p in state.get("passages", [])],
                    "pii_kinds": state.get("pii_kinds", []), "route_error": state.get("route_error")},
        )
        return {}

    graph = StateGraph(AnswerState)
    for name, node in (("identity", identity), ("privacy", privacy), ("retrieve", retrieve), ("assess", assess),
                       ("answer", answer), ("route", route), ("audit", audit)):
        graph.add_node(name, node)
    graph.set_entry_point("identity")
    graph.add_edge("identity", "privacy")
    graph.add_edge("privacy", "retrieve")
    graph.add_edge("retrieve", "assess")
    graph.add_conditional_edges("assess", after_assess, {"answer": "answer", "route": "route"})
    graph.add_edge("answer", "audit")
    graph.add_edge("route", "audit")
    graph.add_edge("audit", END)
    return graph.compile()


def _evidence_snapshot(passage: dict) -> dict:
    return {
        "passage_key": passage["passage_key"],
        "version": passage["version"],
        "chunk_index": passage["chunk_index"],
        "product": passage["product"],
        "topic": passage["topic"],
        "claim_value": passage["claim_value"],
        "heading": passage["heading"],
        "content": passage["content"],
        "source_doc": passage["source_doc"],
        "source_owner": passage["source_owner"],
        "origin": passage["origin"],
        "score": round(passage["score"], 4),
    }


def new_request_id() -> str:
    return uuid.uuid4().hex
