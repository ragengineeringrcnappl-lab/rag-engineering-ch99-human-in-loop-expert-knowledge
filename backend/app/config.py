"""Runtime configuration, loaded from environment variables (12-factor style).

Every secret has a development default so `docker compose up --build` works out of the box.
`validate()` refuses those defaults when ENVIRONMENT=production.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEV_SECRET_MARKER = "change-me"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    service_name: str
    environment: str
    database_url: str
    identity_secret: str
    service_secret: str
    control_plane_url: str
    control_plane_timeout_seconds: float
    token_ttl_seconds: int
    embedding_model_id: str
    embedding_dimensions: int
    corpus_path: str
    identities_path: str
    reviewers_path: str
    ingest_on_start: bool
    demo_identity_enabled: bool
    low_confidence_threshold: float
    min_evidence_coverage: float
    conflict_min_score: float
    duplicate_window_days: int

    def validate(self) -> None:
        if self.environment != "production":
            return
        for name, value in (
            ("IDENTITY_SECRET", self.identity_secret),
            ("SERVICE_SECRET", self.service_secret),
        ):
            if value == DEV_SECRET_MARKER or len(value) < 32:
                raise RuntimeError(f"{name} must be a strong secret (32+ chars) in production")
        if self.demo_identity_enabled:
            raise RuntimeError("DEMO_IDENTITY_ENABLED must be false in production")


def load_settings() -> Settings:
    settings = Settings(
        service_name=os.getenv("SERVICE_NAME", "data-plane"),
        environment=os.getenv("ENVIRONMENT", "development"),
        database_url=os.getenv("DATABASE_URL", "postgresql://mi:mi@localhost:5432/medinfo"),
        identity_secret=os.getenv("IDENTITY_SECRET", DEV_SECRET_MARKER),
        service_secret=os.getenv("SERVICE_SECRET", DEV_SECRET_MARKER),
        control_plane_url=os.getenv("CONTROL_PLANE_URL", "http://localhost:8001"),
        control_plane_timeout_seconds=float(os.getenv("CONTROL_PLANE_TIMEOUT_SECONDS", "2.0")),
        token_ttl_seconds=int(os.getenv("TOKEN_TTL_SECONDS", "3600")),
        embedding_model_id=os.getenv("EMBEDDING_MODEL_ID", "local-hash-1536"),
        embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1536")),
        corpus_path=os.getenv("CORPUS_PATH", "/app/data/fixtures/product_information_corpus.json"),
        identities_path=os.getenv("IDENTITIES_PATH", "/app/data/fixtures/identities.json"),
        reviewers_path=os.getenv("REVIEWERS_PATH", "/app/data/fixtures/reviewers.json"),
        ingest_on_start=_env_bool("INGEST_ON_START", False),
        demo_identity_enabled=_env_bool("DEMO_IDENTITY_ENABLED", True),
        low_confidence_threshold=float(os.getenv("LOW_CONFIDENCE_THRESHOLD", "0.22")),
        min_evidence_coverage=float(os.getenv("MIN_EVIDENCE_COVERAGE", "0.5")),
        conflict_min_score=float(os.getenv("CONFLICT_MIN_SCORE", "0.15")),
        duplicate_window_days=int(os.getenv("DUPLICATE_WINDOW_DAYS", "90")),
    )
    settings.validate()
    return settings
