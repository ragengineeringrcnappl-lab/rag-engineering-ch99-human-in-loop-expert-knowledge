"""Control plane API (review, routing, publication governance, metrics, audit). Port 8001 inside compose.

It never answers a user question. It decides who reviews what, records every decision, and controls
what may enter the knowledge base. The data plane calls it only to create review cases.

Run: uvicorn app.control_plane.api:app --port 8001
Docs: http://localhost:8001/docs  (Swagger)   http://localhost:8001/redoc
"""

from __future__ import annotations

import hmac
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agents import audit_agent, identity_agent, routing_agent
from app.agents.evidence_agent import Thresholds
from app.agents.review_agent import CaseState, DecisionInput, plan_claim
from app.agents.privacy_agent import question_hash
from app.audit.store import AuditStore
from app.config import load_settings
from app.control_plane import directory
from app.control_plane.intake import create_case
from app.control_plane.publication import approve, publish, rollback
from app.db.store import Store
from app.errors import GovernanceError
from app.feature_flags import load_flags
from app.llm.embeddings import build_embedder
from app.models import (
    ApprovalIn,
    CaseCreated,
    CaseDetail,
    CaseIntake,
    CaseSummary,
    ChangeOut,
    ClaimResult,
    DecisionIn,
    DecisionResult,
    LoginRequest,
    PassageOut,
    PublishResult,
    ReviewerOut,
    ReviewerUpdate,
    RollbackIn,
    RollbackResult,
    TokenResponse,
)
from app.runtime import Deps
from app.security.tokens import issue_token
from app.workflows.review_graph import run_review, to_view

SERVICE_IDENTITY = "data-plane"
TAGS = [
    {"name": "auth", "description": "Demo login with no password. Replace with OIDC in production."},
    {"name": "policy", "description": "The review policy: triggers, queues, separation-of-duties rules."},
    {"name": "intake", "description": "Internal endpoint called by the data plane to open a review case."},
    {"name": "reviewers", "description": "Reviewer directory: expertise, conflicts of interest, capacity, load."},
    {"name": "cases", "description": "Review queue. Claim, decide, adjudicate. Reviewers see only their queues."},
    {"name": "publication", "description": "Corrections to the knowledge base: approve, publish, roll back."},
    {"name": "knowledge", "description": "Versioned approved passages (active, superseded, withdrawn)."},
    {"name": "metrics", "description": "Review latency, acceptance, agreement, recurrence and queue depth."},
    {"name": "audit", "description": "Read-only, append-only audit events. Auditors only."},
    {"name": "health", "description": "Liveness and database check."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    flags = load_flags()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    store = Store(pool)
    audit = AuditStore(pool)
    deps = Deps(settings=settings, flags=flags, store=store, audit=audit,
                embedder=build_embedder(settings, flags), answerer=None,
                thresholds=Thresholds(low_confidence=settings.low_confidence_threshold,
                                      min_coverage=settings.min_evidence_coverage,
                                      conflict_min_score=settings.conflict_min_score),
                control=None)
    app.state.deps = deps
    app.state.identities = directory.load_identities(settings.identities_path)
    directory.seed_reviewers(store, settings.reviewers_path)
    yield
    pool.close()


app = FastAPI(
    title="Medical Information Expert Review — Control Plane",
    version="1.0.0",
    summary="Review queue, routing, adjudication, publication governance, metrics and audit (Chapter 99).",
    description=(
        "Human-in-the-loop governance for a pharmaceutical medical-information assistant. All content is SYNTHETIC. "
        "This is not medical advice. Reviewers decide on cases; a correction reaches the knowledge base only after "
        "source-owner and compliance approval, a passing evaluation gate, and reusable consent."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


@app.exception_handler(GovernanceError)
async def governance_error(_request: Request, exc: GovernanceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.as_detail()})


def deps_of(request: Request) -> Deps:
    return request.app.state.deps


def current_actor(request: Request, authorization: str | None = Header(default=None)) -> dict:
    return identity_agent.verify_claims(authorization, request.app.state.deps.settings.identity_secret)


def _iso(value) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def conflicting_keys(evidence: list[dict]) -> list[str]:
    """Passage keys whose topic (within one product) has more than one claim value across the evidence."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for item in evidence:
        groups.setdefault((item.get("product"), item.get("topic")), []).append(item)
    keys: list[str] = []
    for members in groups.values():
        if len({m.get("claim_value") for m in members}) > 1:
            keys.extend(m["passage_key"] for m in members)
    return sorted(set(keys))


# ---------- health, policy, auth ----------
@app.get("/health", tags=["health"], summary="Liveness and database check")
def health(request: Request) -> dict:
    deps = deps_of(request)
    with deps.store.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "service": "control-plane", "index_version": deps.store.index_version()}


@app.get("/v1/review-policy", tags=["policy"], summary="Review triggers, queues, thresholds and separation-of-duties rules",
         response_description="The policy the data plane and this service enforce.")
def review_policy(request: Request, _actor: dict = Depends(current_actor)) -> dict:
    settings = deps_of(request).settings
    return {
        "triggers": {
            "HIGH_RISK_TOPIC": "question keyword or supporting passage in overdose, pregnancy, pediatric, contraindications",
            "USER_ESCALATION": "requester asked for an expert",
            "SOURCE_CONFLICT": "two supporting passages of the same product and topic disagree on the claim value",
            "EVIDENCE_INSUFFICIENT": f"the best passage covers less than {settings.min_evidence_coverage:.0%} of the question terms",
            "LOW_CONFIDENCE": f"best similarity below {settings.low_confidence_threshold}",
        },
        "queue_precedence": ["high_risk", "user_escalation", "source_conflict", "evidence_gap", "low_confidence"],
        "priority": {"1": "high_risk, user_escalation", "2": "source_conflict", "3": "evidence_gap, low_confidence"},
        "reviews_required": {"high_risk": 2, "user_escalation": 2, "others": 1},
        "adjudication": "conflicting final decisions go to an adjudicator; the outcome is never last-write-wins",
        "publication": "reusable consent + source owner approval + compliance approval + evaluation gate (top 3) + re-index",
        "separation_of_duties": [
            "reviewers cannot approve or publish changes",
            "the approver cannot be the proposer or any reviewer who decided on the case",
            "source-owner approval must come from the named owner of the passage",
            "a requester cannot review their own case",
            "an adjudicator cannot be one of the reviewers",
        ],
    }


@app.post("/v1/auth/login", tags=["auth"], response_model=TokenResponse, summary="Demo login (no password)")
def login(body: LoginRequest, request: Request) -> TokenResponse:
    """Issues a signed token for a demo identity from identities.json. Disabled when DEMO_IDENTITY_ENABLED=false."""
    deps = deps_of(request)
    if not deps.settings.demo_identity_enabled:
        raise HTTPException(status_code=404, detail="demo identities are disabled")
    identity = request.app.state.identities.get(body.user_id)
    if identity is None:
        raise HTTPException(status_code=404, detail="unknown demo identity")
    token = issue_token({"sub": body.user_id, "name": identity["name"], "roles": identity["roles"]},
                        deps.settings.identity_secret, deps.settings.token_ttl_seconds)
    return TokenResponse(access_token=token, expires_in=deps.settings.token_ttl_seconds, subject_id=body.user_id,
                         display_name=identity["name"], roles=identity["roles"])


# ---------- internal intake ----------
@app.post("/v1/internal/cases", tags=["intake"], response_model=CaseCreated, status_code=201,
          summary="Open a review case from a data-plane trigger (service credentials required)",
          responses={401: {"description": "Service credentials rejected"}})
def intake(body: CaseIntake, request: Request,
           x_service_identity: str | None = Header(default=None),
           x_service_key: str | None = Header(default=None)) -> CaseCreated:
    """The data plane sends a redacted query, the draft and the evidence snapshot. The case is routed at once.

    If this call fails, the data plane withholds the answer (fail closed). No case and no answer are created.
    """
    deps = deps_of(request)
    if x_service_identity != SERVICE_IDENTITY or not x_service_key or not hmac.compare_digest(
            x_service_key, deps.settings.service_secret):
        raise HTTPException(status_code=401, detail="service credentials rejected")
    return create_case(deps, body, actor={"sub": SERVICE_IDENTITY, "roles": ["service"]})


# ---------- reviewers ----------
def _reviewer_out(row: dict) -> ReviewerOut:
    return ReviewerOut(reviewer_id=row["reviewer_id"], display_name=row["display_name"], roles=row["roles"],
                       expertise=row["expertise"], conflict_products=row["conflict_products"],
                       capacity=row["capacity"], load=row["load"], active=row["active"])


@app.get("/v1/reviewers", tags=["reviewers"], response_model=list[ReviewerOut],
         summary="Reviewer directory with current load")
def list_reviewers(request: Request, actor: dict = Depends(current_actor)) -> list[ReviewerOut]:
    identity_agent.require_roles(actor, "platform_admin", "auditor")
    return [_reviewer_out(r) for r in deps_of(request).store.reviewers()]


@app.patch("/v1/reviewers/{reviewer_id}", tags=["reviewers"], response_model=ReviewerOut,
           summary="Change a reviewer's expertise, conflicts, capacity or active flag",
           responses={404: {"description": "Unknown reviewer"}})
def update_reviewer(reviewer_id: str, body: ReviewerUpdate, request: Request,
                    actor: dict = Depends(current_actor)) -> ReviewerOut:
    identity_agent.require_roles(actor, "platform_admin")
    deps = deps_of(request)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        raise HTTPException(status_code=422, detail="nothing to update")
    if not deps.store.update_reviewer(reviewer_id, fields):
        raise HTTPException(status_code=404, detail="unknown reviewer")
    with deps.store.tx() as conn:
        audit_agent.record(deps.audit, service="control-plane", action="reviewer.update", resource=reviewer_id,
                           outcome="updated", actor=actor, detail={"fields": sorted(fields)}, conn=conn)
    return _reviewer_out(deps.store.reviewer(reviewer_id))


# ---------- cases ----------
def _can_read_case(actor: dict, row: dict, decided: set[str]) -> bool:
    roles = actor.get("roles", [])
    if "medical_reviewer" in roles:
        return row["assigned_reviewer"] == actor["sub"] or actor["sub"] in decided
    if "adjudicator" in roles:
        return row["status"] == "awaiting_adjudication" or actor["sub"] in decided
    return "auditor" in roles


@app.get("/v1/cases", tags=["cases"], response_model=list[CaseSummary], summary="Review queue (metadata only)")
def list_cases(request: Request, queue: str | None = Query(default=None), status: str | None = Query(default=None),
               actor: dict = Depends(current_actor)) -> list[CaseSummary]:
    """Reviewers see their own assignments and unassigned cases in their queues. Auditors see everything."""
    store = deps_of(request).store
    roles = actor.get("roles", [])
    rows = store.list_cases(queue=queue, status=status)
    if "auditor" in roles or "platform_admin" in roles:
        return [_summary_from_list(r) for r in rows]
    if "adjudicator" in roles:
        return [_summary_from_list(r) for r in rows if r["status"] == "awaiting_adjudication"]
    if "medical_reviewer" in roles:
        me = store.reviewer(actor["sub"])
        expertise = set(me["expertise"]) if me else set()
        visible = [r for r in rows if r["assigned_reviewer"] == actor["sub"]
                   or (r["assigned_reviewer"] is None and r["queue"] in expertise)]
        return [_summary_from_list(r) for r in visible]
    raise HTTPException(status_code=403, detail="no review queue for this role")


def _summary_from_list(row: dict) -> CaseSummary:
    """Maps a case row (or list row) to the public summary. Timestamps become ISO strings."""
    return CaseSummary(**{**row, "created_at": _iso(row["created_at"])})


@app.get("/v1/cases/{case_id}", tags=["cases"], response_model=CaseDetail,
         summary="Case detail: redacted query, draft, evidence with versions, uncertainty reason and decisions",
         responses={403: {"description": "Not assigned to you"}, 404: {"description": "No such case"}})
def get_case(case_id: str, request: Request, actor: dict = Depends(current_actor)) -> CaseDetail:
    store = deps_of(request).store
    row = store.case(case_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no such case")
    decisions = store.decisions(case_id)
    decided = {d["reviewer_id"] for d in decisions}
    if not _can_read_case(actor, row, decided):
        raise HTTPException(status_code=403, detail="this case is not assigned to you")
    return CaseDetail(
        **_summary_from_list(row).model_dump(),
        query_redacted=row["query_redacted"], draft_answer=row["draft_answer"],
        uncertainty_reason=row["uncertainty_reason"], evidence=row["evidence"],
        decisions=decisions, final_decision=row["final_decision"], final_consent=row["final_consent"],
        conflicting_passages=conflicting_keys(row["evidence"]),
    )


@app.post("/v1/cases/{case_id}/claim", tags=["cases"], response_model=ClaimResult,
          summary="Claim an unassigned case in your queue (expertise, conflicts and capacity are checked)",
          responses={403: {"description": "Not eligible"}, 409: {"description": "Already claimed or not claimable"}})
def claim(case_id: str, request: Request, actor: dict = Depends(current_actor)) -> ClaimResult:
    identity_agent.require_roles(actor, "medical_reviewer")
    deps = deps_of(request)
    with deps.store.tx() as conn:
        row = deps.store.case(case_id, conn=conn, lock=True)
        if row is None:
            raise HTTPException(status_code=404, detail="no such case")
        reviewer = deps.store.reviewer(actor["sub"], conn=conn)
        if reviewer is None:
            raise HTTPException(status_code=403, detail="reviewer is not in the directory")
        view = to_view(reviewer)
        decided = {d["reviewer_id"] for d in deps.store.decisions_conn(conn, case_id)}
        reason = routing_agent.ineligibility(view, role="medical_reviewer", queue=row["queue"],
                                             product=row["product"], requester_id=row["requester_id"],
                                             prior_deciders=decided)
        state = CaseState(case_id=case_id, status=row["status"], version=row["version"],
                          assigned_reviewer=row["assigned_reviewer"], required_reviews=row["required_reviews"],
                          queue=row["queue"], priority=row["priority"], evidence_keys=[],
                          requester_id=row["requester_id"], product=row["product"])
        next_status = plan_claim(state, actor["sub"], deps.store.decisions_conn(conn, case_id),
                                 reviewer_is_eligible=reason is None)
        deps.store.update_case(conn, case_id, {"assigned_reviewer": actor["sub"], "status": next_status}, None)
        audit_agent.record(deps.audit, service="control-plane", action="case.claim", resource=case_id,
                           outcome=next_status, actor=actor, conn=conn)
    return ClaimResult(case_id=case_id, status=next_status, assigned_reviewer=actor["sub"])


def _decide(request: Request, case_id: str, body: DecisionIn, actor: dict, mode: str) -> DecisionResult:
    deps = deps_of(request)
    inp = DecisionInput(
        decision=body.decision, rationale=body.rationale, correction=body.correction,
        claim_value=body.claim_value, source_reference=body.source_reference, consent_scope=body.consent_scope,
    )
    with deps.store.tx() as conn:
        result = run_review(deps, conn, mode=mode, case_id=case_id, reviewer=actor, inp=inp,
                            expected_version=body.expected_version,
                            request_id=f"dec-{case_id}-{int(time.time() * 1000)}")
    return DecisionResult(case_id=case_id, decision_id=result["decision_id"], status=result["status"],
                          version=result["version"], change_id=result["change_id"], notes=result["notes"])


@app.post("/v1/cases/{case_id}/decisions", tags=["cases"], response_model=DecisionResult,
          summary="Record a reviewer decision: accept, amend, reject, request_evidence or escalate",
          responses={
              403: {"description": "Not assigned, or wrong role"},
              409: {"description": "Stale version, case not open, or duplicate decision"},
              422: {"description": "Validation failed (for example PII in text, or a missing correction)"},
          })
def decide(case_id: str, body: DecisionIn, request: Request, actor: dict = Depends(current_actor)) -> DecisionResult:
    """Append-only. A reviewer's final decision cannot be edited. A second reviewer agrees or triggers adjudication."""
    return _decide(request, case_id, body, actor, "review")


@app.post("/v1/cases/{case_id}/adjudications", tags=["cases"], response_model=DecisionResult,
          summary="Adjudicate conflicting reviews (adjudicator role only)",
          responses={403: {"description": "Adjudicator role required or reviewer conflict"},
                     409: {"description": "Case is not awaiting adjudication"}})
def adjudicate(case_id: str, body: DecisionIn, request: Request, actor: dict = Depends(current_actor)) -> DecisionResult:
    return _decide(request, case_id, body, actor, "adjudication")


# ---------- publication ----------
def _change_out(store: Store, row: dict) -> ChangeOut:
    approvals = [{k: _iso(v) if k == "decided_at" else v for k, v in a.items()} for a in store.approvals(row["change_id"])]
    return ChangeOut(
        change_id=row["change_id"], case_id=row["case_id"], passage_key=row["passage_key"], product=row["product"],
        proposed_by=row["proposed_by"], source_owner=row["source_owner"], source_version=row["source_version"],
        new_version=row["new_version"], new_claim_value=row["new_claim_value"], new_content=row["new_content"],
        index_version=row["index_version"], evaluation_ref=row["evaluation_ref"], rollback_ref=row["rollback_ref"],
        status=row["status"], approvals=approvals,
    )


@app.get("/v1/changes", tags=["publication"], response_model=list[ChangeOut],
         summary="Publication records (PublicationRecord) with approvals")
def list_changes(request: Request, _actor: dict = Depends(current_actor)) -> list[ChangeOut]:
    store = deps_of(request).store
    return [_change_out(store, row) for row in store.list_changes()]


@app.get("/v1/changes/{change_id}", tags=["publication"], response_model=ChangeOut,
         responses={404: {"description": "No such change"}})
def get_change(change_id: str, request: Request, _actor: dict = Depends(current_actor)) -> ChangeOut:
    store = deps_of(request).store
    row = store.change(change_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no such change")
    return _change_out(store, row)


@app.post("/v1/changes/{change_id}/approvals", tags=["publication"], summary="Approve or reject a change (dual approval)",
          responses={403: {"description": "Role missing, not the named owner, or separation of duties"},
                     409: {"description": "Change not pending, or approval already recorded"}})
def approve_change(change_id: str, body: ApprovalIn, request: Request,
                   actor: dict = Depends(current_actor)) -> dict:
    return approve(deps_of(request), change_id, actor=actor, approver_role=body.approver_role,
                   decision=body.decision, rationale=body.rationale)


@app.post("/v1/changes/{change_id}/publish", tags=["publication"], response_model=PublishResult,
          summary="Publish an approved change after the evaluation gate and re-index",
          responses={409: {"description": "Approvals incomplete, consent missing, or the gate failed"}})
def publish_change(change_id: str, request: Request, actor: dict = Depends(current_actor)) -> PublishResult:
    identity_agent.require_roles(actor, "platform_admin")
    return PublishResult(**publish(deps_of(request), change_id, actor=actor))


@app.post("/v1/changes/{change_id}/rollback", tags=["publication"], response_model=RollbackResult,
          summary="Withdraw a published correction, restore the previous version and re-index",
          responses={409: {"description": "Only a published change can be rolled back"}})
def rollback_change(change_id: str, body: RollbackIn, request: Request,
                    actor: dict = Depends(current_actor)) -> RollbackResult:
    identity_agent.require_roles(actor, "compliance_approver", "platform_admin")
    return RollbackResult(**rollback(deps_of(request), change_id, actor=actor, reason=body.reason))


# ---------- knowledge ----------
@app.get("/v1/passages", tags=["knowledge"], response_model=list[PassageOut],
         summary="Approved passages and their versions (filter by product and status)")
def passages(request: Request, product: str | None = Query(default=None), status: str | None = Query(default=None),
             _actor: dict = Depends(current_actor)) -> list[PassageOut]:
    rows = deps_of(request).store.passages(product=product, status=status)
    return [PassageOut(**r) for r in rows]


# ---------- metrics and audit ----------
@app.get("/v1/metrics", tags=["metrics"], summary="Review latency, acceptance, agreement, recurrence and queue depth",
         responses={403: {"description": "auditor or platform_admin role required"}})
def metrics(request: Request, actor: dict = Depends(current_actor)) -> dict:
    identity_agent.require_roles(actor, "auditor", "platform_admin")
    return deps_of(request).store.metrics()


@app.get("/v1/audit/events", tags=["audit"], summary="Append-only audit events (no question text, no rationale text)",
         responses={403: {"description": "auditor role required"}})
def audit_events(request: Request, limit: int = Query(default=100, ge=1, le=500),
                 actor: dict = Depends(current_actor)) -> list[dict]:
    identity_agent.require_roles(actor, "auditor")
    rows = deps_of(request).audit.list_events(limit=limit)
    return rows
