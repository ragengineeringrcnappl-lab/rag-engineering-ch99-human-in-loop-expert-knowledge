"""Routing agent. Chooses a reviewer for a queue.

A reviewer is eligible only when all of these hold (checked in this order, each with a reason):
  1. the account is active and has the required role (medical_reviewer, or adjudicator for adjudication)
  2. the reviewer's expertise includes the queue (adjudicators are not queue-bound)
  3. the product is not in the reviewer's conflict_products (conflict of interest)
  4. the requester is not the reviewer (no self-review)
  5. the reviewer has not already decided on this case (independent second review)
  6. the reviewer has spare capacity (open cases < capacity)
Among eligible reviewers the least loaded wins; ties go to the lowest reviewer_id, so routing is deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ReviewerView:
    reviewer_id: str
    roles: tuple[str, ...]
    expertise: tuple[str, ...]
    conflict_products: tuple[str, ...]
    capacity: int
    load: int
    active: bool = True


@dataclass
class RoutingResult:
    reviewer_id: str | None
    log: list[str] = field(default_factory=list)


def ineligibility(
    reviewer: ReviewerView,
    *,
    role: str,
    queue: str | None,
    product: str,
    requester_id: str,
    prior_deciders: set[str],
) -> str | None:
    if not reviewer.active:
        return "inactive"
    if role not in reviewer.roles:
        return f"missing role {role}"
    if queue is not None and role == "medical_reviewer" and queue not in reviewer.expertise:
        return f"no expertise for queue {queue}"
    if product in reviewer.conflict_products:
        return f"conflict of interest with {product}"
    if reviewer.reviewer_id == requester_id:
        return "requester cannot review own case"
    if reviewer.reviewer_id in prior_deciders:
        return "already decided on this case"
    if reviewer.load >= reviewer.capacity:
        return "at capacity"
    return None


def choose_reviewer(
    reviewers: list[ReviewerView],
    *,
    role: str,
    queue: str | None,
    product: str,
    requester_id: str,
    prior_deciders: set[str] | None = None,
) -> RoutingResult:
    prior = prior_deciders or set()
    log: list[str] = []
    eligible: list[ReviewerView] = []
    for reviewer in sorted(reviewers, key=lambda r: r.reviewer_id):
        reason = ineligibility(
            reviewer, role=role, queue=queue, product=product, requester_id=requester_id, prior_deciders=prior
        )
        if reason:
            log.append(f"{reviewer.reviewer_id}: skipped ({reason})")
        else:
            eligible.append(reviewer)
    if not eligible:
        log.append("no eligible reviewer: case stays in the queue")
        return RoutingResult(reviewer_id=None, log=log)
    chosen = min(eligible, key=lambda r: (r.load, r.reviewer_id))
    log.append(f"{chosen.reviewer_id}: chosen (load {chosen.load} of {chosen.capacity})")
    return RoutingResult(reviewer_id=chosen.reviewer_id, log=log)
