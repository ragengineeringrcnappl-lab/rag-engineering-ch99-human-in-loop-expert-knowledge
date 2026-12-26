"""Review triggers, queue precedence and risk tiering. Boundary values are tested on purpose."""

import pytest

from app.agents.evidence_agent import Thresholds, assess, coverage

TH = Thresholds(low_confidence=0.22, min_coverage=0.5, conflict_min_score=0.15)
STORAGE_TEXT = "Store Veloxa tablets below 25 C in the original blister pack to protect them from moisture."


def p(key, score, topic="storage", claim="below 25 C", product="Veloxa", content=STORAGE_TEXT, heading="Storage"):
    return {"passage_key": key, "score": score, "topic": topic, "claim_value": claim, "product": product,
            "content": content, "heading": heading}


def test_a_well_supported_answer_needs_no_review():
    result = assess("How should Veloxa tablets be stored?", [p("VLX-STORAGE", 0.42)], escalated=False, thresholds=TH)
    assert result.triggers == []
    assert result.queue is None and result.required_reviews == 1
    assert result.coverage == 1.0
    assert result.uncertainty_reason.startswith("sufficient")


def test_low_confidence_fires_just_below_the_threshold_and_not_at_it():
    below = assess("How should Veloxa tablets be stored?", [p("VLX-STORAGE", 0.2199)], escalated=False, thresholds=TH)
    at = assess("How should Veloxa tablets be stored?", [p("VLX-STORAGE", 0.22)], escalated=False, thresholds=TH)
    assert "LOW_CONFIDENCE" in below.triggers
    assert "LOW_CONFIDENCE" not in at.triggers


def test_evidence_coverage_boundary_is_inclusive_at_half():
    # Question terms: veloxa, storage, temperature, blister -> the passage holds exactly two of four.
    question = "Veloxa storage temperature blister?"
    half = p("A", 0.5, content="Veloxa storage is covered here.", heading="Other")
    assert coverage(question, half) == pytest.approx(0.5)
    assert "EVIDENCE_INSUFFICIENT" not in assess(question, [half], escalated=False, thresholds=TH).triggers
    weaker = p("A", 0.5, content="Veloxa is covered here.", heading="Other")
    assert "EVIDENCE_INSUFFICIENT" in assess(question, [weaker], escalated=False, thresholds=TH).triggers


def test_no_passages_is_zero_confidence_and_insufficient_evidence():
    result = assess("anything about storage?", [], escalated=False, thresholds=TH)
    assert result.confidence == 0.0
    assert {"LOW_CONFIDENCE", "EVIDENCE_INSUFFICIENT"} <= set(result.triggers)
    assert result.queue == "evidence_gap"


def test_a_question_about_an_unrelated_product_term_is_insufficient_even_with_a_similar_score():
    result = assess("Does Pulmora interact with grapefruit juice?",
                    [p("PLM-STORAGE", 0.30, product="Pulmora", content="Do not puncture the canister.", heading="Storage")],
                    escalated=False, thresholds=TH)
    assert "EVIDENCE_INSUFFICIENT" in result.triggers


def test_conflicting_claims_on_the_same_product_and_topic_are_a_source_conflict():
    result = assess("max dose?", [p("VLX-DOSE-USPI", 0.6, "dosing", "20 mg per day", content="maximum daily dose"),
                                  p("VLX-DOSE-LEAFLET", 0.55, "dosing", "15 mg per day", content="maximum daily dose")],
                    escalated=False, thresholds=TH)
    assert "SOURCE_CONFLICT" in result.triggers
    assert result.conflicting_keys == ["VLX-DOSE-LEAFLET", "VLX-DOSE-USPI"]
    assert result.queue == "source_conflict" and result.priority == 2


def test_a_conflicting_passage_at_exactly_the_conflict_minimum_is_counted():
    at = assess("max dose?", [p("A", 0.6, "dosing", "20 mg", content="daily dose"),
                              p("B", 0.15, "dosing", "15 mg", content="daily dose")], escalated=False, thresholds=TH)
    below = assess("max dose?", [p("A", 0.6, "dosing", "20 mg", content="daily dose"),
                                 p("B", 0.1499, "dosing", "15 mg", content="daily dose")], escalated=False, thresholds=TH)
    assert "SOURCE_CONFLICT" in at.triggers
    assert "SOURCE_CONFLICT" not in below.triggers


def test_same_claim_from_two_sources_is_not_a_conflict():
    result = assess("max dose?", [p("A", 0.6, "dosing", "20 mg"), p("B", 0.5, "dosing", "20 mg")],
                    escalated=False, thresholds=TH)
    assert "SOURCE_CONFLICT" not in result.triggers


def test_same_topic_on_different_products_is_not_a_conflict():
    result = assess("dose?", [p("A", 0.6, "dosing", "20 mg", "Veloxa"), p("B", 0.5, "dosing", "2 mg", "Nerolin")],
                    escalated=False, thresholds=TH)
    assert "SOURCE_CONFLICT" not in result.triggers


@pytest.mark.parametrize("question", [
    "Can Veloxa be used in pregnancy?", "Is Nerolin safe for an infant?", "What is an overdose plan?",
    "Is Pulmora used in children?", "Is this contraindicated?",
])
def test_high_risk_keywords_route_to_the_high_risk_queue(question):
    result = assess(question, [p("A", 0.6, content=question, heading="x")], escalated=False, thresholds=TH)
    assert "HIGH_RISK_TOPIC" in result.triggers
    assert result.risk_tier == "high" and result.queue == "high_risk" and result.priority == 1
    assert result.required_reviews == 2


def test_the_best_passage_topic_is_high_risk_but_a_weaker_passage_is_not():
    best = assess("tell me about it", [p("A", 0.6, "pregnancy", "avoid")], escalated=False, thresholds=TH)
    weaker = assess("tell me about it", [p("A", 0.6, "storage", "x"), p("B", 0.3, "pregnancy", "avoid")],
                    escalated=False, thresholds=TH)
    assert "HIGH_RISK_TOPIC" in best.triggers
    assert "HIGH_RISK_TOPIC" not in weaker.triggers


def test_user_escalation_is_priority_one_with_two_reviews():
    result = assess("How should Veloxa tablets be stored?", [p("VLX-STORAGE", 0.42)], escalated=True, thresholds=TH)
    assert result.queue == "user_escalation" and result.priority == 1 and result.required_reviews == 2


def test_queue_precedence_puts_high_risk_before_conflict():
    result = assess("pregnancy dose?", [p("A", 0.6, "dosing", "20 mg", content="daily dose pregnancy"),
                                        p("B", 0.5, "dosing", "15 mg", content="daily dose")],
                    escalated=False, thresholds=TH)
    assert {"HIGH_RISK_TOPIC", "SOURCE_CONFLICT"} <= set(result.triggers)
    assert result.queue == "high_risk"


def test_uncertainty_reason_names_each_trigger():
    result = assess("grapefruit juice?", [p("A", 0.10, content="Do not puncture the canister.", heading="Storage")],
                    escalated=False, thresholds=TH)
    assert "top similarity 0.10" in result.uncertainty_reason
    assert "covers" in result.uncertainty_reason
