"""Publication flow: approve, publish (with the evaluation gate and re-index) and rollback.

Each function runs in one transaction. The evaluation gate is computed before the transaction. A failed
gate is recorded in its own transaction, so the audit trail keeps the failure even though publication is refused.
"""

from __future__ import annotations

import hashlib

from psycopg.errors import UniqueViolation

from app.agents import audit_agent, evaluation_agent, publication_agent
from app.errors import GovernanceError
from app.llm.embeddings import passage_embedding_text, vector_literal
from app.ingestion.chunking import chunk_text
from app.runtime import Deps

GATE_TOP_K = 3


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def approve(deps: Deps, change_id: str, *, actor: dict, approver_role: str, decision: str, rationale: str) -> dict:
    store = deps.store
    with store.tx() as conn:
        change = store.change(change_id, conn=conn, lock=True)
        if change is None:
            raise GovernanceError(404, "CHANGE_NOT_FOUND", "no such change")
        case = store.case(change["case_id"], conn=conn)
        deciders = {d["reviewer_id"] for d in store.decisions_conn(conn, change["case_id"])}
        publication_agent.check_approval(
            change, approver_id=actor["sub"], approver_role=approver_role, approver_roles=actor["roles"],
            case_deciders=deciders,
        )
        try:
            store.insert_approval(conn, {"change_id": change_id, "approver_id": actor["sub"],
                                         "approver_role": approver_role, "decision": decision,
                                         "rationale": rationale})
        except UniqueViolation as exc:
            raise GovernanceError(409, "APPROVAL_EXISTS", f"a {approver_role} decision is already recorded") from exc
        approvals = store.approvals(change_id, conn=conn)
        state = publication_agent.approvals_state(approvals)
        if state == "rejected":
            store.update_change(conn, change_id, {"status": "rejected"})
            store.update_case(conn, case["case_id"], {"status": "withdrawn"}, None)
        elif state == "approved":
            store.update_change(conn, change_id, {"status": "approved"})
        audit_agent.record(
            deps.audit, service="control-plane", action="change.approve", resource=change_id,
            outcome=f"{decision}:{state}", actor=actor, reason_code=approver_role.upper(),
            detail={"approver_role": approver_role, "rationale_chars": len(rationale)}, conn=conn,
        )
    return {"change_id": change_id, "status": "rejected" if state == "rejected" else
            ("approved" if state == "approved" else "pending_approval"), "approvals": state}


def publish(deps: Deps, change_id: str, *, actor: dict) -> dict:
    store = deps.store
    change = store.change(change_id)
    if change is None:
        raise GovernanceError(404, "CHANGE_NOT_FOUND", "no such change")
    case = store.case(change["case_id"])
    approvals = store.approvals(change_id)
    publication_agent.check_publishable(change, approvals, consent=case["final_consent"])

    question_vector = deps.embedder.embed_query(case["query_redacted"])
    chunks = chunk_text(change["new_content"])
    vectors = deps.embedder.embed_documents(
        [passage_embedding_text(change['product'], 'Expert-corrected statement', c) for c in chunks])
    others = [
        (row["passage_key"], row["vector"])
        for row in store.active_for_product(change["product"], exclude_key=change["passage_key"])
    ]
    if deps.flags["eval_gate_enabled"]:
        gate = evaluation_agent.run_gate(question_vector, change["passage_key"], vectors, others, top_k=GATE_TOP_K,
                                         min_score=deps.thresholds.low_confidence)
    else:
        gate = {"passed": True, "rank": None, "top_k": GATE_TOP_K, "candidate_score": None, "ranking": [],
                "skipped": True}
    ref = evaluation_agent.evaluation_ref(change_id, gate)

    if not gate["passed"]:
        with store.tx() as conn:
            store.update_change(conn, change_id, {"status": "eval_failed", "evaluation_ref": ref})
            audit_agent.record(deps.audit, service="control-plane", action="change.publish", resource=change_id,
                               outcome="eval_failed", actor=actor, reason_code="EVAL_GATE_FAILED",
                               detail={"gate": gate, "evaluation_ref": ref}, conn=conn)
        raise GovernanceError(409, "EVAL_GATE_FAILED",
                              f"candidate ranked {gate['rank']}; the gate requires the top {GATE_TOP_K}")

    with store.tx() as conn:
        locked = store.change(change_id, conn=conn, lock=True)
        if locked["status"] != "approved":
            raise GovernanceError(409, "CHANGE_NOT_APPROVED", f"change is {locked['status']}")
        old = store.active_chunks(change["passage_key"], conn=conn)
        topic = old[0]["topic"] if old else change["passage_key"]
        index_version = store.bump_index(conn)
        store.set_active_status(conn, change["passage_key"], "active", "superseded")
        rows = []
        for index, (text, vector) in enumerate(zip(chunks, vectors)):
            rows.append({
                "passage_key": change["passage_key"], "version": change["new_version"], "chunk_index": index,
                "product": change["product"], "topic": topic, "claim_value": change["new_claim_value"],
                "heading": "Expert-corrected statement", "content": text,
                "source_doc": f"{change['passage_key']} corrected via {change_id}",
                "source_owner": change["source_owner"], "origin": "expert_correction", "status": "active",
                "change_id": change_id, "index_version": index_version,
                "embedding_model": deps.settings.embedding_model_id, "content_sha256": _sha(text),
                "embedding": vector_literal(vector),
            })
        store.insert_chunks(conn, rows)
        store.update_change(conn, change_id, {"status": "published", "index_version": index_version,
                                              "evaluation_ref": ref})
        store.update_case(conn, change["case_id"], {"status": "published"}, None)
        audit_agent.record(deps.audit, service="control-plane", action="change.publish", resource=change_id,
                           outcome="published", actor=actor, reason_code="DUAL_APPROVED_EVAL_PASSED",
                           detail={"index_version": index_version, "new_version": change["new_version"],
                                   "superseded_version": change["source_version"], "gate": gate,
                                   "evaluation_ref": ref}, conn=conn)
    return {"change_id": change_id, "status": "published", "index_version": index_version,
            "evaluation_ref": ref, "gate": gate}


def rollback(deps: Deps, change_id: str, *, actor: dict, reason: str) -> dict:
    store = deps.store
    with store.tx() as conn:
        change = store.change(change_id, conn=conn, lock=True)
        if change is None:
            raise GovernanceError(404, "CHANGE_NOT_FOUND", "no such change")
        publication_agent.check_rollback(change)
        # Withdraw the correction first, so the previous version can become the single active version.
        withdrawn = store.set_chunk_status(conn, change["passage_key"], change["new_version"], "withdrawn")
        index_version = store.bump_index(conn)
        restored = store.version_rows(conn, change["passage_key"], change["source_version"])
        for row in restored:
            vector = deps.embedder.embed_documents(
                [passage_embedding_text(row["product"], row["heading"], row["content"])])[0]
            store.reindex_chunk(conn, row["id"], vector_literal(vector), index_version, deps.settings.embedding_model_id)
        store.set_chunk_status(conn, change["passage_key"], change["source_version"], "active")
        rollback_ref = f"RB-{change_id}-{index_version}"
        store.update_change(conn, change_id, {"status": "rolled_back", "rollback_ref": rollback_ref,
                                              "index_version": index_version})
        store.update_case(conn, change["case_id"], {"status": "withdrawn"}, None)
        audit_agent.record(deps.audit, service="control-plane", action="change.rollback", resource=change_id,
                           outcome="rolled_back", actor=actor, reason_code="WITHDRAWN",
                           detail={"reason_chars": len(reason), "withdrawn_chunks": withdrawn,
                                   "restored_version": change["source_version"], "index_version": index_version,
                                   "rollback_ref": rollback_ref}, conn=conn)
    return {"change_id": change_id, "status": "rolled_back", "rollback_ref": rollback_ref,
            "index_version": index_version, "restored_version": change["source_version"]}
