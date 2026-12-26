"""Runs schema.sql once per deployment. Compose runs this as a one-shot `migrate` service.

Usage: python -m app.db.migrate
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import psycopg

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def run(database_url: str, attempts: int = 30) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    for attempt in range(1, attempts + 1):
        try:
            with psycopg.connect(database_url, autocommit=True) as conn:
                conn.execute(sql)
            print("schema applied", flush=True)
            return
        except psycopg.OperationalError as exc:
            print(f"database not ready (attempt {attempt}/{attempts}): {exc}", flush=True)
            time.sleep(2)
    raise SystemExit("could not connect to the database")


if __name__ == "__main__":
    run(os.getenv("DATABASE_URL", "postgresql://mi:mi@localhost:5432/medinfo"))
    sys.exit(0)
