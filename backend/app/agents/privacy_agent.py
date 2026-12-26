"""Privacy agent. Keeps patient-identifying text out of review queues, evidence and logs.

Redaction is pattern based and deliberately conservative: it catches e-mail addresses, phone-like
numbers (9 or more digits), medical record or patient identifiers and dates of birth. It is a
control for the teaching system, not a validated de-identification method.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_CANDIDATE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_PATIENT_ID = re.compile(r"(?i:\bMRN|\bNHS|\bpatient id|\bpatient)[\s:#-]*(?-i:[A-Z0-9][A-Z0-9-]{3,})\b")
_DOB = re.compile(r"(?i)\b(?:DOB|date of birth)\b[\s:]*[\w/.-]+")
_STOPWORDS = {
    "the", "and", "for", "are", "what", "which", "how", "does", "with", "from", "that", "this", "can",
    "who", "when", "where", "need", "must", "have", "has", "not", "you", "your", "about", "is", "of",
    "in", "to", "be", "on", "it", "an", "a", "any", "should", "after", "before", "they", "their",
}


@dataclass(frozen=True)
class Redaction:
    text: str
    kinds: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.kinds)


def redact(text: str) -> Redaction:
    kinds: list[str] = []
    result = _EMAIL.sub(lambda m: kinds.append("email") or "[EMAIL]", text)

    def phone(match: re.Match) -> str:
        digits = sum(ch.isdigit() for ch in match.group(0))
        if digits >= 9:
            kinds.append("phone")
            return "[PHONE]"
        return match.group(0)

    result = _PHONE_CANDIDATE.sub(phone, result)
    result = _PATIENT_ID.sub(lambda m: kinds.append("patient_id") or "[PATIENT-ID]", result)
    result = _DOB.sub(lambda m: kinds.append("date_of_birth") or "[DOB]", result)
    return Redaction(text=result, kinds=sorted(set(kinds)))


def normalized_key(text: str, product: str | None) -> str:
    """Stable key for duplicate detection: lower-case content words, sorted, plus the product."""
    words = sorted({w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS and len(w) > 1})
    raw = f"{(product or '').lower()}|{' '.join(words)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def question_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
