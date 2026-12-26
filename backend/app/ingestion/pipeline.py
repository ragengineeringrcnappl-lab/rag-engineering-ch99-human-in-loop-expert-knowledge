"""Ingestion pipeline for the approved product-information corpus.

    load_corpus (validate) -> chunk (LangChain splitter) -> embed (LangChain Embeddings) -> upsert (versioned)

Ingestion is idempotent. A section whose active chunks already match the corpus is skipped. A changed
section gets a new version and the old one is superseded, the same rule publication uses.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.ingestion.chunking import chunk_text
from app.llm.embeddings import passage_embedding_text, vector_literal

REQUIRED_SECTION_FIELDS = ("passage_key", "topic", "claim_value", "heading", "content")
REQUIRED_DOC_FIELDS = ("doc_id", "product", "owner", "source_doc", "sections")


class CorpusError(ValueError):
    """The corpus failed validation. Nothing is written when this is raised."""


def load_corpus(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not data.get("documents"):
        raise CorpusError("corpus has no documents")
    seen: set[str] = set()
    for doc in data["documents"]:
        missing = [f for f in REQUIRED_DOC_FIELDS if f not in doc]
        if missing:
            raise CorpusError(f"document {doc.get('doc_id', '?')} is missing {missing}")
        for section in doc["sections"]:
            missing = [f for f in REQUIRED_SECTION_FIELDS if not str(section.get(f, "")).strip()]
            if missing:
                raise CorpusError(f"section {section.get('passage_key', '?')} is missing {missing}")
            if section["passage_key"] in seen:
                raise CorpusError(f"duplicate passage_key {section['passage_key']}")
            seen.add(section["passage_key"])
    return data


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ingest(pool, embedder, *, corpus_path: str, embedding_model_id: str) -> dict:
    corpus = load_corpus(corpus_path)
    report = {"documents_seen": len(corpus["documents"]), "sections_seen": 0, "sections_ingested": 0,
              "sections_skipped": 0, "chunks_written": 0, "embedding_model": embedding_model_id}
    for doc in corpus["documents"]:
        for section in doc["sections"]:
            report["sections_seen"] += 1
            chunks = chunk_text(section["content"])
            hashes = [_sha(c) for c in chunks]
            with pool.connection() as conn:
                with conn.transaction():
                    active = conn.execute(
                        "SELECT chunk_index, content_sha256 FROM kb.passages WHERE passage_key = %s AND status = 'active' "
                        "ORDER BY chunk_index",
                        (section["passage_key"],),
                    ).fetchall()
                    if [a["content_sha256"] for a in active] == hashes:
                        report["sections_skipped"] += 1
                        continue
                    last = conn.execute(
                        "SELECT COALESCE(MAX(version), 0) AS v FROM kb.passages WHERE passage_key = %s",
                        (section["passage_key"],),
                    ).fetchone()["v"]
                    index_version = conn.execute(
                        "SELECT index_version FROM kb.index_state WHERE id = 1"
                    ).fetchone()["index_version"]
                    conn.execute(
                        "UPDATE kb.passages SET status = 'superseded' WHERE passage_key = %s AND status = 'active'",
                        (section["passage_key"],),
                    )
                    vectors = embedder.embed_documents(
                        [passage_embedding_text(doc['product'], section['heading'], c) for c in chunks])
                    for index, (text, vector, digest) in enumerate(zip(chunks, vectors, hashes)):
                        conn.execute(
                            """INSERT INTO kb.passages (passage_key, version, chunk_index, product, topic, claim_value,
                                   heading, content, source_doc, source_owner, origin, status, change_id,
                                   index_version, embedding_model, content_sha256, embedding)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'label', 'active', NULL,
                                   %s, %s, %s, %s::vector)""",
                            (section["passage_key"], last + 1, index, doc["product"], section["topic"],
                             section["claim_value"], section["heading"], text, doc["source_doc"], doc["owner"],
                             index_version, embedding_model_id, digest, vector_literal(vector)),
                        )
                        report["chunks_written"] += 1
                    report["sections_ingested"] += 1
    return report
