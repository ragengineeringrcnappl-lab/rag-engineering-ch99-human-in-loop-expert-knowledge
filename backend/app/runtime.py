"""Dependency containers. Built once at startup and passed to agents and workflows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Deps:
    settings: Any
    flags: dict[str, bool]
    store: Any
    audit: Any
    embedder: Any
    answerer: Any
    thresholds: Any
    control: Any  # httpx.AsyncClient pointed at the control plane (data plane only)
