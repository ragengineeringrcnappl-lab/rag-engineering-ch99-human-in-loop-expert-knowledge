"""Feedback agent. Turns an amended, consented reviewer decision into the next passage version.

Feedback never changes the knowledge base directly. It produces a candidate that the publication agent
proposes, two approvers must accept, and the evaluation gate must pass.
"""

from __future__ import annotations

import hashlib

from app.errors import GovernanceError


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply_feedback(
    *,
    current_content: str,
    correction: str,
    claim_value: str,
    source_reference: str,
    consent_scope: str,
) -> dict:
    if consent_scope != "reusable":
        raise GovernanceError(409, "CONSENT_REQUIRED", "the reviewer did not consent to reuse of this correction")
    body = " ".join(correction.split())
    if body.lower() == " ".join(current_content.split()).lower():
        raise GovernanceError(422, "NO_CHANGE", "the correction does not change the approved text")
    content = f"{body} [Source reference: {source_reference}. Expert-corrected synthetic content.]"
    return {"content": content, "claim_value": claim_value.strip(), "content_sha256": _digest(content)}
