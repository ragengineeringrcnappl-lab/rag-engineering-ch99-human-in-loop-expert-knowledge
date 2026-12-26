"""Answer agent. Produces the draft that either goes to the requester or to a reviewer.

The label is always attached. Automated answers are labelled as NOT reviewed by an expert. Only
answers that come from a passage created by an expert correction are labelled
reviewed-by-simulated-expert, because that correction went through review and publication.
"""

from __future__ import annotations

SYNTHETIC_LABEL = "SYNTHETIC DATA - NOT MEDICAL ADVICE"
REVIEW_AUTOMATED = "automated_unreviewed"
REVIEW_EXPERT = "reviewed_by_simulated_expert"
REVIEW_PENDING = "pending_expert_review"


def review_status_for(passages: list[dict]) -> str:
    if passages and passages[0].get("origin") == "expert_correction":
        return REVIEW_EXPERT
    return REVIEW_AUTOMATED


async def draft(answerer, question: str, passages: list[dict], max_output_tokens: int) -> str:
    if not passages:
        return "The approved sources do not contain an answer to this question."
    return await answerer.answer(question, passages, max_output_tokens)
