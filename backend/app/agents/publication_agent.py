"""Publication agent. Controlled release of corrections into the knowledge base.

Rules enforced here (pure functions; the API layer persists the result in one transaction):
  * a change needs reusable consent from the reviewer
  * the change is proposed by the reviewer's amendment, never by the reviewer alone
  * dual approval: one source_owner (the named owner of the passage) and one compliance_approver
  * separation of duties: neither approver may be the proposer or any reviewer who decided on the case
  * a reviewer or adjudicator cannot approve, whatever their other roles
  * publication requires both approvals and a passing evaluation gate (see evaluation_agent)
  * rollback restores the previous version and re-indexes it
"""

from __future__ import annotations

from app.agents.feedback_agent import apply_feedback
from app.errors import GovernanceError

APPROVER_ROLES = ("source_owner", "compliance_approver")


def propose(*, case: dict, proposer_id: str, active_chunks: list[dict], max_version: int) -> dict:
    """Builds the change record from a closed amendment. The store assigns change_id and persists it."""
    if not active_chunks:
        raise GovernanceError(422, "PASSAGE_NOT_FOUND", "the source passage has no active version to correct")
    ordered = sorted(active_chunks, key=lambda c: c["chunk_index"])
    current = " ".join(c["content"] for c in ordered)
    old = ordered[0]
    feedback = apply_feedback(
        current_content=current,
        correction=case["final_correction"] or "",
        claim_value=case["final_claim_value"] or "",
        source_reference=case["final_source_ref"] or "",
        consent_scope=case["final_consent"] or "case_only",
    )
    return {
        "passage_key": old["passage_key"],
        "product": case["product"],
        "proposed_by": proposer_id,
        "source_owner": old["source_owner"],
        "source_version": old["version"],
        "new_version": max_version + 1,  # highest version ever stored, so withdrawn versions are never reused
        "new_content": feedback["content"],
        "new_claim_value": feedback["claim_value"],
        "new_content_sha256": feedback["content_sha256"],
        "status": "pending_approval",
    }


def check_approval(change: dict, *, approver_id: str, approver_role: str, approver_roles: list[str],
                   case_deciders: set[str]) -> None:
    if approver_role not in APPROVER_ROLES:
        raise GovernanceError(422, "INVALID_APPROVER_ROLE", "approver_role must be source_owner or compliance_approver")
    if approver_role not in approver_roles:
        raise GovernanceError(403, "ROLE_REQUIRED", f"role {approver_role} is required to approve this change")
    if change["status"] != "pending_approval":
        raise GovernanceError(409, "CHANGE_NOT_PENDING", f"change is {change['status']}")
    if approver_role == "source_owner" and approver_id != change["source_owner"]:
        raise GovernanceError(403, "NOT_SOURCE_OWNER", "only the named source owner of this passage can approve as owner")
    if approver_id == change["proposed_by"] or approver_id in case_deciders:
        raise GovernanceError(403, "SEPARATION_OF_DUTIES",
                              "approvers cannot be the proposer or a reviewer who decided on the case")


def approvals_state(approvals: list[dict]) -> str:
    """Returns 'approved' when both roles approved, 'rejected' when any approver rejected, else 'pending'."""
    if any(a["decision"] == "reject" for a in approvals):
        return "rejected"
    roles = {a["approver_role"] for a in approvals if a["decision"] == "approve"}
    return "approved" if {"source_owner", "compliance_approver"} <= roles else "pending"


def check_publishable(change: dict, approvals: list[dict], *, consent: str | None) -> None:
    if change["status"] != "approved":
        raise GovernanceError(409, "CHANGE_NOT_APPROVED", f"change is {change['status']}; it must be approved to publish")
    if approvals_state(approvals) != "approved":
        raise GovernanceError(409, "APPROVALS_INCOMPLETE", "both the source owner and compliance must approve")
    if consent != "reusable":
        raise GovernanceError(409, "CONSENT_REQUIRED", "the reviewer's consent does not allow reuse")


def check_rollback(change: dict) -> None:
    if change["status"] != "published":
        raise GovernanceError(409, "NOT_PUBLISHED", f"only a published change can be rolled back (status {change['status']})")
