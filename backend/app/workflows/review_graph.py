"""LangGraph workflow for the review path (control plane). One reviewer decision, or one adjudication:

    plan --> propose_change (only for a reusable-consent amendment) --> persist --> audit

Everything runs inside one database transaction that the caller opens. The plan is computed under a
row lock with an optimistic version check. Any GovernanceError raised in a node rolls back the whole
transaction, so a decision is never recorded without its case update or its publication change.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from psycopg.errors import UniqueViolation

from app.agents import adjudication_agent, audit_agent, publication_agent, review_agent, routing_agent
from app.agents.privacy_agent import redact
from app.errors import GovernanceError
from app.runtime import Deps


class ReviewState(TypedDict, total=False):
    conn: Any
    mode: str
    case_id: str
    reviewer: dict[str, Any]
    inp: review_agent.DecisionInput
    expected_version: int | None
    case_row: dict[str, Any]
    case: review_agent.CaseState
    prior: list[dict[str, Any]]
    plan: review_agent.ReviewPlan
    change: dict[str, Any] | None
    decision_id: int | None
    routing_log: list[str]
    change_id: str | None
    new_version: int | None
    request_id: str


def to_view(row: dict) -> routing_agent.ReviewerView:
    return routing_agent.ReviewerView(
        reviewer_id=row["reviewer_id"],
        roles=tuple(row["roles"]),
        expertise=tuple(row["expertise"]),
        conflict_products=tuple(row["conflict_products"]),
        capacity=row["capacity"],
        load=row["load"],
        active=row["active"],
    )


def build_review_graph(deps: Deps):
    store = deps.store

    def load(state: ReviewState) -> dict:
        conn = state["conn"]
        row = store.case(state["case_id"], conn=conn, lock=True)
        if row is None:
            raise GovernanceError(404, "CASE_NOT_FOUND", "no such case")
        case = review_agent.CaseState(
            case_id=row["case_id"], status=row["status"], version=row["version"],
            assigned_reviewer=row["assigned_reviewer"], required_reviews=row["required_reviews"],
            queue=row["queue"], priority=row["priority"], evidence_keys=list(row["evidence_keys"]),
            requester_id=row["requester_id"], product=row["product"], first_reviewed_at=row["first_reviewed_at"],
        )
        prior = [d for d in store.decisions_conn(conn, state["case_id"])]
        return {"case_row": row, "case": case, "prior": prior}

    def plan(state: ReviewState) -> dict:
        reviewer, inp, case = state["reviewer"], state["inp"], state["case"]
        if state["mode"] == "adjudication":
            result = adjudication_agent.plan_adjudication(case, reviewer["sub"], reviewer["roles"], inp, state["prior"])
        else:
            if "medical_reviewer" not in reviewer["roles"]:
                raise GovernanceError(403, "ROLE_REQUIRED", "role medical_reviewer is required to decide on a case")
            result = review_agent.plan_review(case, reviewer["sub"], inp, state["prior"])
        return {"plan": result}

    def propose_change(state: ReviewState) -> dict:
        plan_ = state["plan"]
        if not plan_.create_change:
            return {"change": None}
        inp, case = state["inp"], state["case"]
        active = store.active_chunks(inp.source_reference, conn=state["conn"])
        proposal = publication_agent.propose(
            case={"product": case.product, "final_correction": inp.correction,
                  "final_claim_value": inp.claim_value, "final_source_ref": inp.source_reference,
                  "final_consent": plan_.final_consent},
            proposer_id=state["reviewer"]["sub"],
            active_chunks=active,
            max_version=store.max_version(inp.source_reference, conn=state["conn"]),
        )
        return {"change": proposal}

    def persist(state: ReviewState) -> dict:
        conn, plan_, inp, case = state["conn"], state["plan"], state["inp"], state["case"]
        now = datetime.now(timezone.utc)
        try:
            decision_id = store.insert_decision(conn, {
                "case_id": case.case_id,
                "reviewer_id": state["reviewer"]["sub"],
                "kind": plan_.kind if plan_.kind == "adjudication" else "review",
                "decision": inp.decision,
                "correction": inp.correction,
                "claim_value": inp.claim_value,
                "rationale": inp.rationale,
                "source_reference": inp.source_reference,
                "consent_scope": inp.consent_scope,
            })
        except UniqueViolation as exc:
            raise GovernanceError(409, "DUPLICATE_DECISION", "this reviewer already decided on the case") from exc

        change_id = None
        if state.get("change") is not None:
            change_id = store.insert_change(conn, {**state["change"], "case_id": case.case_id})

        fields = {
            "status": plan_.new_status,
            "assigned_reviewer": plan_.assigned_reviewer,
            "queue": plan_.queue,
            "priority": plan_.priority,
        }
        if plan_.set_first_review:
            fields["first_reviewed_at"] = now
        if plan_.closes:
            fields.update({
                "closed_at": now,
                "final_decision": plan_.final_decision,
                "final_correction": inp.correction,
                "final_claim_value": inp.claim_value,
                "final_source_ref": inp.source_reference,
                "final_consent": plan_.final_consent,
            })
        version = store.update_case(conn, case.case_id, fields, state.get("expected_version"))
        return {"decision_id": decision_id, "change_id": change_id, "new_version": version}

    def reroute(state: ReviewState) -> dict:
        """Returns an unassigned case to a queue, routing it to an eligible reviewer when one exists."""
        plan_, case = state["plan"], state["case"]
        if plan_.new_status not in ("open", "awaiting_second_review", "awaiting_evidence"):
            return {"routing_log": []}
        views = [to_view(r) for r in store.reviewers(state["conn"])]
        prior_ids = {d["reviewer_id"] for d in state["prior"]} | {state["reviewer"]["sub"]}
        result = routing_agent.choose_reviewer(
            views, role="medical_reviewer", queue=plan_.queue, product=case.product,
            requester_id=case.requester_id, prior_deciders=prior_ids,
        )
        if result.reviewer_id:
            next_status = "awaiting_second_review" if plan_.new_status == "awaiting_second_review" else "in_review"
            store.update_case(state["conn"], case.case_id, {"assigned_reviewer": result.reviewer_id, "status": next_status}, None)
        return {"routing_log": result.log}

    def audit(state: ReviewState) -> dict:
        plan_ = state["plan"]
        audit_agent.record(
            deps.audit,
            service="control-plane",
            action="case.adjudicate" if state["mode"] == "adjudication" else "case.decide",
            resource=state["case_id"],
            outcome=plan_.new_status,
            actor=state["reviewer"],
            request_id=state.get("request_id"),
            reason_code=plan_.decision.upper(),
            detail={"decision": plan_.decision, "consent_scope": state["inp"].consent_scope,
                    "change_id": state.get("change_id"), "notes": plan_.notes,
                    "routing": state.get("routing_log", []),
                    "pii_check": redact(state["inp"].rationale).changed},
            conn=state["conn"],
        )
        return {}

    graph = StateGraph(ReviewState)
    for name, node in (("load", load), ("plan", plan), ("propose_change", propose_change),
                       ("persist", persist), ("audit", audit)):
        graph.add_node(name, node)
    graph.set_entry_point("load")
    graph.add_edge("load", "plan")
    graph.add_conditional_edges("plan", lambda s: "propose_change" if s["plan"].create_change else "persist",
                                {"propose_change": "propose_change", "persist": "persist"})
    graph.add_node("reroute", reroute)
    graph.add_edge("propose_change", "persist")
    graph.add_edge("persist", "reroute")
    graph.add_edge("reroute", "audit")
    graph.add_edge("audit", END)
    return graph.compile()


def run_review(deps: Deps, conn, *, mode: str, case_id: str, reviewer: dict, inp, expected_version, request_id: str) -> dict:
    graph = build_review_graph(deps)
    state = graph.invoke({
        "conn": conn, "mode": mode, "case_id": case_id, "reviewer": reviewer, "inp": inp,
        "expected_version": expected_version, "request_id": request_id,
    })
    plan_ = state["plan"]
    # Read the version after rerouting, so the caller's next write is not rejected as stale.
    fresh = deps.store.case(case_id, conn=conn)
    return {
        "decision_id": state["decision_id"],
        "status": plan_.new_status,
        "version": fresh["version"],
        "change_id": state.get("change_id"),
        "notes": plan_.notes + state.get("routing_log", []),
    }

