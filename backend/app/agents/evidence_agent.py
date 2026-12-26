"""Evidence agent. Decides whether a human must review the answer, and why.

Triggers (any one routes the case to a reviewer queue):
  HIGH_RISK_TOPIC       the question has a high-impact keyword, or the best passage is about a high-impact topic
  USER_ESCALATION       the requester asked for an expert
  SOURCE_CONFLICT       approved passages of the same product and topic give different claim values
  EVIDENCE_INSUFFICIENT the best passage does not cover the question's content terms (coverage below the minimum)
  LOW_CONFIDENCE        the best similarity score is below LOW_CONFIDENCE_THRESHOLD

Queue precedence follows the order above. High-risk and escalated cases need two independent reviews.
Thresholds are calibrated on the train split of data/fixtures/eval_queries.json (see docs/evaluation).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.llm.embeddings import content_terms

HIGH_RISK_TOPICS = frozenset({"overdose", "pregnancy", "pediatric", "contraindications"})
HIGH_RISK_KEYWORDS = (
    "overdos", "pregnan", "breastfe", "child", "infant", "pediatric", "paediatric", "lethal",
    "suicid", "contraindicat", "poison",
)
QUEUE_BY_TRIGGER = {
    "HIGH_RISK_TOPIC": ("high_risk", 1),
    "USER_ESCALATION": ("user_escalation", 1),
    "SOURCE_CONFLICT": ("source_conflict", 2),
    "EVIDENCE_INSUFFICIENT": ("evidence_gap", 3),
    "LOW_CONFIDENCE": ("low_confidence", 3),
}


@dataclass(frozen=True)
class Thresholds:
    low_confidence: float = 0.22
    min_coverage: float = 0.5
    conflict_min_score: float = 0.15


@dataclass
class Assessment:
    triggers: list[str] = field(default_factory=list)
    risk_tier: str = "low"
    queue: str | None = None
    priority: int | None = None
    required_reviews: int = 1
    confidence: float = 0.0
    coverage: float = 0.0
    uncertainty_reason: str = ""
    conflicting_keys: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.triggers)


def coverage(question: str, passage: dict) -> float:
    """Share of the question's content terms that appear in the passage (heading and product included)."""
    terms = content_terms(question)
    if not terms:
        return 1.0
    text = f"{passage.get('product', '')} {passage.get('heading', '')} {passage.get('content', '')}"
    return len(terms & content_terms(text)) / len(terms)


def _high_risk_keyword(question: str) -> bool:
    lowered = question.lower()
    return any(keyword in lowered for keyword in HIGH_RISK_KEYWORDS)


def assess(question: str, passages: list[dict], *, escalated: bool, thresholds: Thresholds) -> Assessment:
    triggers: list[str] = []
    best = max(passages, key=lambda p: p["score"]) if passages else None
    confidence = round(best["score"], 4) if best else 0.0
    best_coverage = round(coverage(question, best), 4) if best else 0.0

    high_risk = _high_risk_keyword(question) or (best is not None and best["topic"] in HIGH_RISK_TOPICS)
    if high_risk:
        triggers.append("HIGH_RISK_TOPIC")
    if escalated:
        triggers.append("USER_ESCALATION")

    conflicting: list[str] = []
    groups: dict[tuple[str, str], list[dict]] = {}
    for passage in passages:
        if passage["score"] >= thresholds.conflict_min_score:
            groups.setdefault((passage["product"], passage["topic"]), []).append(passage)
    for members in groups.values():
        if len({m["claim_value"] for m in members}) > 1:
            conflicting.extend(m["passage_key"] for m in members)
    if conflicting:
        triggers.append("SOURCE_CONFLICT")

    if best is None or best_coverage < thresholds.min_coverage:
        triggers.append("EVIDENCE_INSUFFICIENT")
    if confidence < thresholds.low_confidence:
        triggers.append("LOW_CONFIDENCE")

    queue = None
    priority = None
    for trigger in QUEUE_BY_TRIGGER:
        if trigger in triggers:
            queue, priority = QUEUE_BY_TRIGGER[trigger]
            break

    reasons = []
    if "LOW_CONFIDENCE" in triggers:
        reasons.append(f"top similarity {confidence:.2f} is below {thresholds.low_confidence:.2f}")
    if "EVIDENCE_INSUFFICIENT" in triggers:
        reasons.append(f"the best passage covers {best_coverage:.0%} of the question terms; "
                       f"{thresholds.min_coverage:.0%} required")
    if "SOURCE_CONFLICT" in triggers:
        reasons.append("approved sources disagree on the same product and topic: " + ", ".join(sorted(set(conflicting))))
    if "HIGH_RISK_TOPIC" in triggers:
        reasons.append("high-impact topic")
    if "USER_ESCALATION" in triggers:
        reasons.append("requester asked for an expert")

    return Assessment(
        triggers=triggers,
        risk_tier="high" if "HIGH_RISK_TOPIC" in triggers else "low",
        queue=queue,
        priority=priority,
        required_reviews=2 if ("HIGH_RISK_TOPIC" in triggers or "USER_ESCALATION" in triggers) else 1,
        confidence=confidence,
        coverage=best_coverage,
        uncertainty_reason="; ".join(reasons) if reasons else "sufficient, consistent and high-confidence evidence",
        conflicting_keys=sorted(set(conflicting)),
    )
