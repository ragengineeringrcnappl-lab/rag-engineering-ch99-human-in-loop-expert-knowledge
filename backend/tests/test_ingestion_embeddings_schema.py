"""Corpus validation, embeddings, token budgets, feature flags and the database schema contract."""

import json
import math
import re
from pathlib import Path

import pytest

from app.feature_flags import load_flags
from app.ingestion.pipeline import CorpusError, load_corpus
from app.llm.budget import approx_tokens, fit_context, truncate_to_tokens
from app.llm.embeddings import HashingEmbeddings, vector_literal
from tests.fakes import FIXTURES

SCHEMA = (Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql").read_text(encoding="utf-8")


def _write(tmp_path, data):
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def _doc(**overrides):
    doc = {"doc_id": "X", "product": "Veloxa", "owner": "own-kim", "source_doc": "src",
           "sections": [{"passage_key": "K1", "topic": "storage", "claim_value": "c", "heading": "h",
                         "content": "Some synthetic statement."}]}
    doc.update(overrides)
    return doc


def test_the_shipped_corpus_is_valid_synthetic_and_covers_all_three_products():
    corpus = load_corpus(str(FIXTURES / "product_information_corpus.json"))
    assert "SYNTHETIC" in corpus["_notice"].upper()
    products = {d["product"] for d in corpus["documents"]}
    assert products == {"Veloxa", "Nerolin", "Pulmora"}
    keys = [s["passage_key"] for d in corpus["documents"] for s in d["sections"]]
    assert len(keys) == len(set(keys)) == 14


def test_a_corpus_document_missing_its_owner_is_refused(tmp_path):
    doc = _doc()
    del doc["owner"]
    with pytest.raises(CorpusError, match="missing"):
        load_corpus(_write(tmp_path, {"documents": [doc]}))


def test_a_section_with_an_empty_claim_is_refused(tmp_path):
    doc = _doc()
    doc["sections"][0]["claim_value"] = "   "
    with pytest.raises(CorpusError, match="claim_value"):
        load_corpus(_write(tmp_path, {"documents": [doc]}))


def test_duplicate_passage_keys_are_refused(tmp_path):
    doc = _doc()
    with pytest.raises(CorpusError, match="duplicate passage_key"):
        load_corpus(_write(tmp_path, {"documents": [doc, _doc(doc_id="Y")]}))


def test_an_empty_corpus_is_refused(tmp_path):
    with pytest.raises(CorpusError, match="no documents"):
        load_corpus(_write(tmp_path, {"documents": []}))


def test_hashing_embeddings_are_deterministic_normalised_and_1536_wide():
    embedder = HashingEmbeddings(1536)
    a = embedder.embed_query("maximum daily dose of Veloxa")
    assert a == embedder.embed_query("maximum daily dose of Veloxa")
    assert len(a) == 1536
    assert math.isclose(math.sqrt(sum(x * x for x in a)), 1.0, rel_tol=1e-6)


def test_related_text_scores_higher_than_unrelated_text():
    embedder = HashingEmbeddings(1536)
    q = embedder.embed_query("How should Veloxa tablets be stored?")
    related = embedder.embed_documents(["Store Veloxa tablets below 25 C in the blister pack."])[0]
    unrelated = embedder.embed_documents(["Freight containers are sealed at the port."])[0]
    dot = lambda x, y: sum(a * b for a, b in zip(x, y))  # noqa: E731
    assert dot(q, related) > dot(q, unrelated)


def test_vector_literal_is_a_pgvector_text_form():
    literal = vector_literal([0.5, -0.25])
    assert literal.startswith("[") and literal.endswith("]")
    assert json.loads(literal) == pytest.approx([0.5, -0.25], abs=1e-7)


def test_token_budget_truncates_and_keeps_rank_order():
    passages = [{"content": "one two three"}, {"content": " ".join(["w"] * 200)}]
    kept = fit_context(passages, max_input_tokens=10)
    assert kept[0]["content"] == "one two three"
    assert len(kept) == 1
    assert approx_tokens("a b c") == 3
    assert len(truncate_to_tokens(" ".join(["w"] * 100), 13).split()) == 10


def test_feature_flags_default_and_environment_override():
    flags = load_flags({})
    assert flags["azure_embeddings_enabled"] is False and flags["eval_gate_enabled"] is True
    flags = load_flags({"FF_EVAL_GATE_ENABLED": "false", "FF_AZURE_CHAT_ENABLED": "1"})
    assert flags["eval_gate_enabled"] is False and flags["azure_chat_enabled"] is True


def test_the_audit_table_is_append_only_by_trigger():
    assert re.search(r"CREATE TRIGGER audit_append_only\s+BEFORE UPDATE OR DELETE ON audit\.events", SCHEMA)
    assert re.search(r"CREATE TRIGGER decisions_append_only\s+BEFORE UPDATE OR DELETE ON review\.decisions", SCHEMA)
    assert re.search(r"CREATE TRIGGER approvals_append_only\s+BEFORE UPDATE OR DELETE ON review\.approvals", SCHEMA)


def test_at_most_one_active_version_per_chunk_is_enforced_by_a_partial_unique_index():
    assert "passages_one_active" in SCHEMA
    assert re.search(r"ON kb\.passages \(passage_key, chunk_index\) WHERE status = 'active'", SCHEMA)


def test_unapproved_status_values_are_constrained_by_check_constraints():
    assert "CHECK (status IN ('active', 'superseded', 'withdrawn'))" in SCHEMA
    assert "CHECK (origin IN ('label', 'expert_correction'))" in SCHEMA
    assert "CHECK (consent_scope IN ('case_only', 'reusable'))" in SCHEMA


def test_the_embedding_column_matches_the_index_limit():
    assert "embedding        vector(1536)" in SCHEMA or "embedding vector(1536)" in SCHEMA
    assert "USING hnsw" in SCHEMA


def test_the_schema_is_idempotent():
    # Triggers are dropped with DROP TRIGGER IF EXISTS before they are created, so they are idempotent too.
    statements = re.findall(r"CREATE (?:TABLE|INDEX|SCHEMA|EXTENSION|SEQUENCE)(?! OR)\s+(?!IF NOT EXISTS)", SCHEMA)
    assert statements == [], f"unguarded CREATE statements: {statements}"
