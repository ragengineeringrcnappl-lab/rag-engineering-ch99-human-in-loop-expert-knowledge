"""Typed contracts for both services. Names follow the PRD (Chapter 99, section 6).

ReviewCase        -> review.cases           (CaseOut / CaseDetail)
ReviewDecision    -> review.decisions       (DecisionOut)
PublicationRecord -> review.changes         (ChangeOut)
Every response that carries an answer also carries SYNTHETIC_LABEL and a review_status.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.answer_agent import SYNTHETIC_LABEL

Decision = Literal["accept", "amend", "reject", "request_evidence", "escalate"]
FinalDecision = Literal["accept", "amend", "reject"]
ConsentScope = Literal["case_only", "reusable"]
ApproverRole = Literal["source_owner", "compliance_approver"]
ReviewStatus = Literal["automated_unreviewed", "reviewed_by_simulated_expert", "pending_expert_review"]


# ---------- authentication ----------
class LoginRequest(BaseModel):
    user_id: str = Field(description="Demo identity id, e.g. req-amara", examples=["req-amara"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    subject_id: str
    display_name: str
    roles: list[str]


# ---------- data plane: ask ----------
class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000, examples=["What is the maximum daily dose of Veloxa for adults?"])
    product: str | None = Field(default=None, description="Restrict retrieval to one product (Veloxa, Nerolin, Pulmora).")
    escalate: bool = Field(default=False, description="The requester asks for an expert to review this answer.")
    top_k: int = Field(default=4, ge=1, le=10)


class EvidenceItem(BaseModel):
    passage_key: str
    version: int
    chunk_index: int
    product: str
    heading: str
    content: str
    source_doc: str
    source_owner: str
    origin: Literal["label", "expert_correction"]
    score: float


class AskResponse(BaseModel):
    request_id: str
    status: Literal["answered", "pending_review", "review_unavailable"]
    label: str = SYNTHETIC_LABEL
    review_status: ReviewStatus
    answer: str | None = Field(default=None, description="Only set when no review trigger fired.")
    case_id: str | None = None
    triggers: list[str] = Field(default_factory=list)
    risk_tier: Literal["low", "high"] = "low"
    queue: str | None = None
    confidence: float
    uncertainty_reason: str
    evidence: list[EvidenceItem] = Field(default_factory=list)
    pii_redacted: bool = False
    latency_ms: float


# ---------- internal: case intake (data plane -> control plane) ----------
class CaseIntake(BaseModel):
    workflow_id: str
    requester_id: str
    product: str | None
    redacted_query: str
    question_sha256: str
    normalized_key: str
    draft_answer: str
    evidence: list[dict[str, Any]]
    evidence_keys: list[str]
    uncertainty_reason: str
    triggers: list[str]
    risk_tier: Literal["low", "high"]
    queue: str
    priority: int = Field(ge=1, le=3)
    required_reviews: int = Field(ge=1, le=2)
    pii_redacted: bool = False


class CaseCreated(BaseModel):
    case_id: str
    status: str
    assigned_reviewer: str | None
    queue: str
    priority: int
    duplicate_of: str | None
    routing_log: list[str]


# ---------- reviewers ----------
class ReviewerOut(BaseModel):
    reviewer_id: str
    display_name: str
    roles: list[str]
    expertise: list[str]
    conflict_products: list[str]
    capacity: int
    load: int
    active: bool


class ReviewerUpdate(BaseModel):
    expertise: list[str] | None = None
    conflict_products: list[str] | None = None
    capacity: int | None = Field(default=None, ge=0, le=50)
    active: bool | None = None


# ---------- review cases ----------
class DecisionIn(BaseModel):
    decision: Decision
    rationale: str = Field(min_length=1, max_length=2000)
    correction: str | None = Field(default=None, max_length=4000)
    claim_value: str | None = Field(default=None, max_length=200)
    source_reference: str | None = Field(
        default=None,
        description="passage_key (shown as evidence) whose approved text the correction replaces. "
                    "Cite the authoritative section inside the correction text.")
    consent_scope: ConsentScope = Field(default="case_only", description="reusable = the correction may be published")
    expected_version: int | None = Field(default=None, description="Case version you read. Stale writes get 409.")


class DecisionOut(BaseModel):
    decision_id: int
    case_id: str
    reviewer_id: str
    kind: str
    decision: str
    correction: str | None
    claim_value: str | None
    rationale: str
    source_reference: str | None
    consent_scope: str
    reviewed_at: str


class CaseSummary(BaseModel):
    case_id: str
    workflow_id: str
    product: str | None
    queue: str
    priority: int
    status: str
    risk_tier: str
    triggers: list[str]
    required_reviews: int
    assigned_reviewer: str | None
    duplicate_of: str | None
    pii_redacted: bool
    created_at: str
    version: int


class CaseDetail(CaseSummary):
    query_redacted: str
    draft_answer: str
    uncertainty_reason: str
    evidence: list[dict[str, Any]]
    decisions: list[DecisionOut]
    final_decision: str | None
    final_consent: str | None
    conflicting_passages: list[str] = Field(default_factory=list)


class ClaimResult(BaseModel):
    case_id: str
    status: str
    assigned_reviewer: str


class DecisionResult(BaseModel):
    case_id: str
    decision_id: int
    status: str
    version: int
    change_id: str | None
    notes: list[str]


# ---------- publication ----------
class ApprovalIn(BaseModel):
    approver_role: ApproverRole
    decision: Literal["approve", "reject"]
    rationale: str = Field(default="", max_length=1000)


class ChangeOut(BaseModel):
    change_id: str
    case_id: str
    passage_key: str
    product: str
    proposed_by: str
    source_owner: str
    source_version: int
    new_version: int
    new_claim_value: str
    new_content: str
    index_version: int | None
    evaluation_ref: str | None
    rollback_ref: str | None
    status: str
    approvals: list[dict[str, Any]] = Field(default_factory=list)


class RollbackIn(BaseModel):
    reason: str = Field(min_length=10, max_length=500)


class PublishResult(BaseModel):
    change_id: str
    status: str
    index_version: int
    evaluation_ref: str
    gate: dict[str, Any]


class RollbackResult(BaseModel):
    change_id: str
    status: str
    rollback_ref: str
    index_version: int
    restored_version: int


class PassageOut(BaseModel):
    id: int
    passage_key: str
    version: int
    chunk_index: int
    product: str
    topic: str
    claim_value: str
    heading: str
    content: str
    source_doc: str
    source_owner: str
    origin: str
    status: str
    change_id: str | None
    index_version: int
