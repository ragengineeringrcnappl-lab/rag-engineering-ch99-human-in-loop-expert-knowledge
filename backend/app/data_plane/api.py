"""Data plane API: the question gateway. Retrieval, triggers, drafting and routing to review.

It answers only from ACTIVE approved passages. When the evidence agent fires a trigger, the answer is
withheld, a review case is opened on the control plane, and the requester receives pending_review.
If the control plane cannot record the case, the response is review_unavailable (fail closed).

Run: uvicorn app.data_plane.api:app --port 8000
Docs: http://localhost:8000/docs  (Swagger)   http://localhost:8000/redoc
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agents.evidence_agent import Thresholds
from app.audit.store import AuditStore
from app.config import load_settings
from app.db.store import Store
from app.feature_flags import load_flags
from app.ingestion.pipeline import CorpusError, ingest
from app.llm.answerer import build_answerer
from app.llm.embeddings import build_embedder
from app.models import AskRequest, AskResponse, EvidenceItem, PassageOut
from app.runtime import Deps
from app.workflows.answer_graph import build_answer_graph, new_request_id

TAGS = [
    {"name": "ask", "description": "Ask a question. Answered only from approved passages; risky ones go to review."},
    {"name": "knowledge", "description": "Active approved passages only. Withdrawn and superseded text is never listed."},
    {"name": "status", "description": "Index version, passage counts, feature flags and control-plane reachability."},
    {"name": "health", "description": "Liveness."},
]

ASK_STATUS_CODES = {"answered": 200, "pending_review": 202, "review_unavailable": 503}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    flags = load_flags()
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=10, open=True, timeout=30,
                          kwargs={"row_factory": dict_row})
    store = Store(pool)
    control = httpx.AsyncClient(base_url=settings.control_plane_url, timeout=settings.control_plane_timeout_seconds)
    deps = Deps(
        settings=settings,
        flags=flags,
        store=store,
        audit=AuditStore(pool),
        embedder=build_embedder(settings, flags),
        answerer=build_answerer(flags),
        thresholds=Thresholds(
            low_confidence=settings.low_confidence_threshold,
            min_coverage=settings.min_evidence_coverage,
            conflict_min_score=settings.conflict_min_score,
        ),
        control=control,
    )
    app.state.deps = deps
    app.state.graph = build_answer_graph(deps)
    if settings.ingest_on_start:
        try:
            ingest(pool, deps.embedder, corpus_path=settings.corpus_path,
                   embedding_model_id=settings.embedding_model_id)
        except CorpusError as exc:
            raise SystemExit(f"corpus failed validation: {exc}") from exc
    yield
    await control.aclose()
    pool.close()


app = FastAPI(
    title="Medical Information Expert Review — Data Plane",
    version="1.0.0",
    summary="Question gateway: approved-passage retrieval, review triggers, drafting and routing (Chapter 99).",
    description=(
        "Every answer is labelled SYNTHETIC DATA - NOT MEDICAL ADVICE. An answer is served directly only when no review "
        "trigger fires. Otherwise the requester gets pending_review, and a reviewer decides on the case."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)


@app.get("/health", tags=["health"], summary="Liveness and database check")
def health(request: Request) -> dict:
    deps: Deps = request.app.state.deps
    with deps.store.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "service": "data-plane"}


@app.post(
    "/v1/ask",
    tags=["ask"],
    response_model=AskResponse,
    summary="Ask a question about approved product information",
    responses={
        200: {"description": "Answered directly from approved passages (no review trigger fired)."},
        202: {"description": "Routed to a reviewer. The answer is withheld until a decision is made."},
        401: {"description": "Missing, invalid or expired token"},
        503: {"description": "The review queue is unavailable. The answer is withheld (fail closed)."},
    },
)
async def ask(body: AskRequest, request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
    """Runs the LangGraph answer workflow: identity, privacy, retrieve, assess, then answer or route, then audit.

    Triggers: HIGH_RISK_TOPIC, USER_ESCALATION, SOURCE_CONFLICT, EVIDENCE_INSUFFICIENT, LOW_CONFIDENCE.
    The question is redacted before retrieval, queueing and logging.
    """
    started = time.perf_counter()
    state = await request.app.state.graph.ainvoke({
        "request_id": new_request_id(),
        "authorization": authorization,
        "question": body.question,
        "product": body.product,
        "escalate": body.escalate,
        "top_k": body.top_k,
    })
    passages = state.get("passages", [])
    assessment = state.get("assessment", {})
    status = state.get("status", "review_unavailable")
    response = AskResponse(
        request_id=state["request_id"],
        status=status,
        review_status=state.get("review_status", "pending_expert_review"),
        answer=state.get("answer") if status == "answered" else None,
        case_id=state.get("case_id"),
        triggers=assessment.get("triggers", []),
        risk_tier=assessment.get("risk_tier", "low"),
        queue=assessment.get("queue"),
        confidence=assessment.get("confidence", 0.0),
        uncertainty_reason=assessment.get("uncertainty_reason", ""),
        evidence=[EvidenceItem(**{k: p[k] for k in EvidenceItem.model_fields}) for p in passages],
        pii_redacted=bool(state.get("pii_kinds")),
        latency_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return JSONResponse(status_code=ASK_STATUS_CODES.get(status, 503), content=response.model_dump())


@app.get("/v1/passages", tags=["knowledge"], response_model=list[PassageOut],
         summary="Active approved passages (what the assistant may cite)")
def active_passages(request: Request, product: str | None = Query(default=None)) -> list[PassageOut]:
    rows = request.app.state.deps.store.passages(product=product, status="active")
    return [PassageOut(**r) for r in rows]


@app.get("/v1/status", tags=["status"], summary="Index version, passage counts, flags and control-plane reachability")
async def status(request: Request) -> dict:
    deps: Deps = request.app.state.deps
    try:
        reply = await deps.control.get("/health")
        control_ok = reply.status_code == 200
    except httpx.HTTPError:
        control_ok = False
    return {
        "index_version": deps.store.index_version(),
        "active_chunks": deps.store.passage_count(),
        "embedding_model": deps.settings.embedding_model_id,
        "flags": deps.flags,
        "thresholds": {
            "low_confidence": deps.thresholds.low_confidence,
            "min_evidence_coverage": deps.thresholds.min_coverage,
            "conflict_min_score": deps.thresholds.conflict_min_score,
        },
        "control_plane_reachable": control_ok,
    }
