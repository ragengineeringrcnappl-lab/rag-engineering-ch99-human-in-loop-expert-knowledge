"""Draft answer generation. Two implementations share one async interface:

* ExtractiveAnswerer (default, offline): returns the sentences that best match the question, cited as [n].
* AzureChatAnswerer (flag FF_AZURE_CHAT_ENABLED=true): an Azure OpenAI chat deployment through LangChain.
  It is instructed to answer only from the numbered sources and to say so when they do not contain the answer.

Both produce a DRAFT. The workflow never shows a draft to the requester when a review trigger fired.
"""

from __future__ import annotations

import os
import re
from typing import Protocol

from app.llm.budget import truncate_to_tokens

STOPWORDS = {
    "the", "and", "for", "are", "what", "which", "how", "does", "with", "from", "that", "this",
    "can", "who", "when", "where", "need", "must", "have", "has", "not", "you", "your", "about",
    "is", "of", "in", "to", "be", "on", "it", "an", "a", "any",
}
SYSTEM_PROMPT = (
    "You draft answers for a pharmaceutical medical-information team. The content is SYNTHETIC. "
    "Use only the numbered sources. Cite sources inline as [n]. If the sources do not contain the "
    "answer, say that the approved sources do not cover it. Never give individual medical advice "
    "and never use outside knowledge."
)
_WORD = re.compile(r"[a-z0-9]+")


class Answerer(Protocol):
    model_id: str

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str: ...


class ExtractiveAnswerer:
    model_id = "extractive-local"

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str:
        if not passages:
            return ""
        terms = {t for t in _WORD.findall(question.lower()) if len(t) > 2 and t not in STOPWORDS}
        candidates: list[tuple[int, int, str, int]] = []
        for number, passage in enumerate(passages, start=1):
            for sentence in re.split(r"(?<=[.!?])\s+", passage["content"]):
                sentence = sentence.strip()
                if not sentence:
                    continue
                overlap = len(terms & set(_WORD.findall(sentence.lower())))
                candidates.append((overlap, -number, sentence, number))
        candidates.sort(reverse=True)
        # The best sentence always; a second one only when it shares at least two question terms with the best.
        picked = candidates[:1]
        if len(candidates) > 1 and candidates[0][0] >= 1 and candidates[1][0] >= max(2, candidates[0][0]):
            picked = candidates[:2]
        text = " ".join(f"{sentence} [{number}]" for _, _, sentence, number in picked)
        return truncate_to_tokens(text, max_output_tokens)


class AzureChatAnswerer:
    def __init__(self):
        from langchain_openai import AzureChatOpenAI

        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        api_key = os.getenv("AZURE_OPENAI_API_KEY")
        if not endpoint or not api_key:
            raise RuntimeError("FF_AZURE_CHAT_ENABLED requires AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY")
        self.model_id = os.getenv("AZURE_CHAT_DEPLOYMENT", "gpt-4o-mini")
        self._llm = AzureChatOpenAI(
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            azure_deployment=self.model_id,
            temperature=0,
        )

    async def answer(self, question: str, passages: list[dict], max_output_tokens: int) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage

        if not passages:
            return ""
        sources = "\n\n".join(f"[{n}] {p['heading']}: {p['content']}" for n, p in enumerate(passages, start=1))
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"Question: {question}\n\nSources:\n{sources}"),
        ]
        response = await self._llm.bind(max_tokens=max_output_tokens).ainvoke(messages)
        return str(response.content)


def build_answerer(flags: dict[str, bool]) -> Answerer:
    if flags["azure_chat_enabled"]:
        return AzureChatAnswerer()
    return ExtractiveAnswerer()
