"""Feature flags. Each flag can be overridden with an FF_<NAME> environment variable.

The Azure flags switch Azure OpenAI resources on or off without a code change.
In Azure Container Apps they are plain environment variables (see deploy/azure/main.bicep).
"""

from __future__ import annotations

import os
from collections.abc import Mapping

DEFAULT_FLAGS: dict[str, bool] = {
    # Use Azure OpenAI text-embedding-3-large instead of the offline hashing embedder.
    "azure_embeddings_enabled": False,
    # Use an Azure OpenAI chat deployment for draft answers instead of the extractive answerer.
    "azure_chat_enabled": False,
    # Flag cases whose query matches an earlier case (same normalized question and product).
    "duplicate_detection_enabled": True,
    # Run the evaluation gate before a correction can be published.
    "eval_gate_enabled": True,
}

_TRUTHY = {"1", "true", "yes", "on"}


def load_flags(environ: Mapping[str, str] | None = None) -> dict[str, bool]:
    env = os.environ if environ is None else environ
    flags = dict(DEFAULT_FLAGS)
    for name in DEFAULT_FLAGS:
        key = f"FF_{name.upper()}"
        if key in env:
            flags[name] = env[key].strip().lower() in _TRUTHY
    return flags
