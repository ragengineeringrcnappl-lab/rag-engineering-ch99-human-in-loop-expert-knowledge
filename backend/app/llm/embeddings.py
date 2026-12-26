"""Embedding providers behind one LangChain-compatible interface.

* Azure OpenAI `text-embedding-3-large` (flag FF_AZURE_EMBEDDINGS_ENABLED=true). Requested with
  `dimensions=1536` so it fits the pgvector HNSW index limit (2000 dims).
* HashingEmbeddings: an offline, deterministic fallback for local runs and tests. It is lexical,
  not semantic. Every passage row stores `embedding_model` and every search matches the model of
  the query, so hashing vectors are never compared with Azure vectors.
"""

from __future__ import annotations

import hashlib
import math
import os
import re

from langchain_core.embeddings import Embeddings

_TOKEN = re.compile(r"[a-z0-9]+")
# Question words and boilerplate carry no topical signal for a lexical embedder.
_FUNCTION_WORDS = frozenset({
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "by", "for", "with", "from", "is", "are", "be",
    "it", "this", "that", "there", "their", "they", "my", "your", "any", "if", "do", "does", "did", "how", "what",
    "which", "when", "where", "who", "can", "should", "will", "would", "could", "may", "might", "must", "about",
    "synthetic", "content", "statement", "s",
})


def _stem(token: str) -> str:
    """Light suffix stripping so 'stored', 'store' and 'stores' share features (no linguistic model needed)."""
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)]
            break
    if token.endswith("e") and len(token) > 3:
        token = token[:-1]
    return token


class HashingEmbeddings(Embeddings):
    model_name = "local-hash-1536"

    def __init__(self, dimensions: int = 1536):
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        tokens = [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in _FUNCTION_WORDS]
        grams = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vector = [0.0] * self.dimensions
        for gram in grams:
            value = int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big")
            sign = -1.0 if (value >> 63) & 1 else 1.0
            vector[value % self.dimensions] += sign
        norm = math.sqrt(sum(component * component for component in vector)) or 1.0
        return [component / norm for component in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def content_terms(text: str) -> set[str]:
    """Stemmed content terms (function words removed). Shared by the lexical embedder and the evidence check."""
    return {_stem(t) for t in _TOKEN.findall(text.lower()) if t not in _FUNCTION_WORDS}


def passage_embedding_text(product: str, heading: str, chunk: str) -> str:
    """Contextual chunk embedding: the product and heading are embedded with the chunk text.

    The stored chunk stays exactly as approved. Only the vector carries the context, so a question that names
    the product or the section ("Veloxa overdose") can match the right chunk.
    """
    return f"{product} {heading}: {chunk}"


def vector_literal(vector: list[float]) -> str:
    """pgvector text form, e.g. '[0.1,0.2]'. Used as a bound parameter with a ::vector cast."""
    return "[" + ",".join(f"{component:.8f}" for component in vector) + "]"


def build_embedder(settings, flags: dict[str, bool]) -> Embeddings:
    if not flags["azure_embeddings_enabled"]:
        return HashingEmbeddings(settings.embedding_dimensions)

    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    if not endpoint or not api_key:
        raise RuntimeError("FF_AZURE_EMBEDDINGS_ENABLED requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY")
    if "text-embedding-3" not in settings.embedding_model_id:
        raise RuntimeError("EMBEDDING_MODEL_ID must name the Azure embedding model when Azure embeddings are on")

    from langchain_openai import AzureOpenAIEmbeddings

    return AzureOpenAIEmbeddings(
        azure_endpoint=endpoint,
        api_key=api_key,
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        azure_deployment=os.getenv("AZURE_EMBEDDING_DEPLOYMENT", "text-embedding-3-large"),
        dimensions=settings.embedding_dimensions,
    )
