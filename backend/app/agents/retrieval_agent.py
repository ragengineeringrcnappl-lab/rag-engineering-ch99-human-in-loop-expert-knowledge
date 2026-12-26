"""Retrieval agent. Embeds the redacted question and searches ACTIVE approved passages only.

Withdrawn, superseded and never-published corrections are not in the search scope, so they cannot
be retrieved as approved knowledge.
"""

from __future__ import annotations

from app.llm.embeddings import vector_literal


def retrieve(store, embedder, question: str, product: str | None, top_k: int) -> list[dict]:
    literal = vector_literal(embedder.embed_query(question))
    return store.search(literal, product, top_k)
