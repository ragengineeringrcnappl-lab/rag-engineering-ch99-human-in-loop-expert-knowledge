"""Chunking with LangChain's recursive splitter. Chunks respect paragraph, sentence and word boundaries."""

from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_SIZE = 500
CHUNK_OVERLAP = 60

_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    separators=["\n\n", "\n", ". ", " ", ""],
)


def chunk_text(text: str) -> list[str]:
    return [chunk.strip() for chunk in _splitter.split_text(text.strip()) if chunk.strip()]
