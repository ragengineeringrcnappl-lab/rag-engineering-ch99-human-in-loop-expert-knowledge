# ADR-001: Split answer and review planes, fail closed on review

Status: accepted for the Chapter 99 reference build. All data is synthetic.

## Context

A medical-information assistant must not release an answer that a qualified person has not checked when the evidence is
weak, conflicting, high-risk or escalated. Reviewed corrections must become part of the knowledge base without being
overwritten, and every decision must be auditable.

## Options considered

| Option | Description | Outcome |
|---|---|---|
| A. Baseline single-service RAG | One FastAPI service retrieves and answers every question. No review path. | Rejected. Answers every question, including the 7 held-out questions that should be routed. |
| B. Review as a post-hoc log | Answer first, log the answer for later review. | Rejected. The answer has already reached the requester. |
| C. Split planes, shared database, fail closed (chosen) | Data plane answers and routes. Control plane owns cases, decisions, approvals and publication. Both use one PostgreSQL 17 + pgvector database. A routed question is withheld, and if the control plane is unreachable the data plane returns `review_unavailable` with no answer. | Chosen. |
| D. Separate database per service | Each plane owns its own database, synchronised by events. | Deferred. Strong isolation, but adds a sync protocol and recovery work that this chapter does not teach. |

## Decision

1. The data plane (`app.data_plane.api`, port 8117) runs a LangGraph answer path: identity, privacy, retrieve, assess,
   answer or route, audit.
2. The control plane (`app.control_plane.api`, port 8116) runs a LangGraph review path: load, plan, propose change,
   persist, reroute, audit. Each review decision runs in one database transaction.
3. The evidence agent withholds an answer on any trigger: HIGH_RISK_TOPIC, USER_ESCALATION, SOURCE_CONFLICT,
   EVIDENCE_INSUFFICIENT or LOW_CONFIDENCE (thresholds in `backend/app/config.py`).
4. Separation of duties is enforced in code: conflicted reviewers, reviewers who already decided, and reviewers at
   capacity are never assigned; approvers cannot be the proposer or a case decider; reviewers cannot approve.
5. Passage versions are never overwritten. Publication supersedes the old version; rollback withdraws the new version,
   reactivates the previous one and re-indexes it.
6. Audit tables (`audit.events`, `review.decisions`, `review.approvals`) are protected by triggers that refuse UPDATE
   and DELETE. The audit trail stores a hash of each question, not the question text.

## Consequences

- Positive: no answer is released without review on the routed paths, and an outage fails closed. Each agent is one file
  and can be tested with fakes (153 unit tests). Publication is gated and reversible.
- Negative: two services and a shared database couple the planes at the data layer. The data plane calls the control
  plane synchronously for routing, so routing latency is on the request path.
- Limits: the offline embedder is lexical, not semantic. Thresholds were calibrated on the 6-question train split only.
  See `docs/evaluation/evaluation-report.md`.
