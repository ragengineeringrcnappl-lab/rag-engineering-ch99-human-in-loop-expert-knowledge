"""In-memory stand-ins for the SQL store, the audit store and the database connection.

They implement the same method names and semantics as app/db/store.py for the calls the workflows make:
  * tx() snapshots state and restores it when an exception escapes, like a rolled-back transaction
  * UNIQUE rules are enforced (one final review per reviewer per case; one approval per role per change;
    one active chunk per passage_key and chunk_index)
Live behaviour against PostgreSQL is covered by test_live_stack.py.
"""

from __future__ import annotations

import copy
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from psycopg.errors import UniqueViolation

from app.agents.evidence_agent import Thresholds
from app.errors import GovernanceError
from app.feature_flags import load_flags
from app.ingestion.chunking import chunk_text
from app.ingestion.pipeline import load_corpus
from app.llm.answerer import ExtractiveAnswerer
from app.llm.embeddings import HashingEmbeddings, vector_literal
from app.runtime import Deps

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures"
FINAL = ("accept", "amend", "reject")
ACTIVE_CASE = ("in_review", "awaiting_second_review", "awaiting_adjudication")


class FakeResult:
    def __init__(self, rows=None):
        self._rows = rows or []
        self.rowcount = len(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeConn:
    def execute(self, sql, params=None):
        return FakeResult()


class FakeAudit:
    def __init__(self):
        self.events: list[dict] = []

    def record(self, **kwargs):
        kwargs.pop("conn", None)
        self.events.append(kwargs)

    def list_events(self, limit=100):
        return list(reversed(self.events))[:limit]


class FakeStore:
    def __init__(self):
        self.cases: dict[str, dict] = {}
        self._decision_rows: list[dict] = []
        self.changes: dict[str, dict] = {}
        self._approval_rows: list[dict] = []
        self._kb_rows: list[dict] = []
        self._reviewer_rows: dict[str, dict] = {}
        self.index = 1
        self.sequences = {"case_seq": 0, "change_seq": 0}
        self.ids = {"passage": 0, "decision": 0}

    # ---- transactions: a failed unit of work leaves no trace
    @contextmanager
    def tx(self):
        snapshot = copy.deepcopy(self.__dict__)
        try:
            yield FakeConn()
        except Exception:
            self.__dict__.clear()
            self.__dict__.update(snapshot)
            raise

    def next_id(self, conn, sequence, prefix):
        self.sequences[sequence] += 1
        return f"{prefix}-{self.sequences[sequence]:06d}"

    # ---- knowledge base
    def search(self, literal, product, top_k):
        query = json.loads(literal)
        rows = []
        for row in self._kb_rows:
            if row["status"] != "active" or (product and row["product"] != product):
                continue
            score = sum(a * b for a, b in zip(query, row["embedding"]))
            rows.append({**{k: v for k, v in row.items() if k != "embedding"}, "score": score})
        rows.sort(key=lambda r: -r["score"])
        return rows[:top_k]

    def active_chunks(self, passage_key, conn=None):
        return sorted([r for r in self._kb_rows if r["passage_key"] == passage_key and r["status"] == "active"],
                      key=lambda r: r["chunk_index"])

    def active_for_product(self, product, exclude_key=None):
        return [{"passage_key": r["passage_key"], "vector": r["embedding"]} for r in self._kb_rows
                if r["status"] == "active" and r["product"] == product and r["passage_key"] != exclude_key]

    def passage_count(self):
        return sum(1 for r in self._kb_rows if r["status"] == "active")

    def passages_of(self, passage_key, version=None):
        return [r for r in self._kb_rows if r["passage_key"] == passage_key and (version is None or r["version"] == version)]

    def insert_chunks(self, conn, rows):
        for row in rows:
            if row["status"] == "active" and any(
                    r["passage_key"] == row["passage_key"] and r["chunk_index"] == row["chunk_index"]
                    and r["status"] == "active" for r in self._kb_rows):
                raise UniqueViolation("one active chunk per passage_key and chunk_index")
            self.ids["passage"] += 1
            self._kb_rows.append({**row, "id": self.ids["passage"], "embedding": json.loads(row["embedding"]),
                                  "created_at": datetime.now(timezone.utc)})

    def set_chunk_status(self, conn, passage_key, version, status):
        count = 0
        for r in self.passages_of(passage_key, version):
            r["status"] = status
            count += 1
        return count

    def set_active_status(self, conn, passage_key, status_from, status_to):
        count = 0
        for r in self._kb_rows:
            if r["passage_key"] == passage_key and r["status"] == status_from:
                r["status"] = status_to
                count += 1
        return count

    def max_version(self, passage_key, conn=None):
        return max((r["version"] for r in self._kb_rows if r["passage_key"] == passage_key), default=0)

    def version_rows(self, conn, passage_key, version):
        return sorted(self.passages_of(passage_key, version), key=lambda r: r["chunk_index"])

    def reindex_chunk(self, conn, row_id, literal, index_version, model):
        for r in self._kb_rows:
            if r["id"] == row_id:
                r["embedding"] = json.loads(literal)
                r["index_version"] = index_version
                r["embedding_model"] = model

    def bump_index(self, conn):
        self.index += 1
        return self.index

    def index_version(self):
        return self.index

    def passages(self, product=None, status=None):
        return [{k: v for k, v in r.items() if k != "embedding"} for r in self._kb_rows
                if (product is None or r["product"] == product) and (status is None or r["status"] == status)]

    # ---- reviewers
    def _load(self, reviewer_id):
        return sum(1 for c in self.cases.values() if c["assigned_reviewer"] == reviewer_id and c["status"] in ACTIVE_CASE)

    def reviewers(self, conn=None):
        return [{**r, "load": self._load(r["reviewer_id"])} for r in self._reviewer_rows.values()]

    def reviewer(self, reviewer_id, conn=None):
        row = self._reviewer_rows.get(reviewer_id)
        return None if row is None else {**row, "load": self._load(reviewer_id)}

    def seed_reviewer(self, conn, row):
        self._reviewer_rows.setdefault(row["reviewer_id"], {**row, "active": True, "synthetic": True})

    def update_reviewer(self, reviewer_id, fields):
        if reviewer_id not in self._reviewer_rows:
            return False
        self._reviewer_rows[reviewer_id].update(fields)
        return True

    # ---- cases
    def insert_case(self, conn, row):
        self.cases[row["case_id"]] = {
            **row, "created_at": datetime.now(timezone.utc), "version": 1, "first_reviewed_at": None,
            "closed_at": None, "final_decision": None, "final_correction": None, "final_claim_value": None,
            "final_source_ref": None, "final_consent": None, "duplicate_of": row.get("duplicate_of"),
        }

    def case(self, case_id, conn=None, lock=False):
        return self.cases.get(case_id)

    def list_cases(self, **kwargs):
        return list(self.cases.values())

    def similar_cases(self, normalized_key, product):
        return [c for c in self.cases.values() if c["normalized_key"] == normalized_key and c["product"] == product]

    def update_case(self, conn, case_id, fields, expected_version):
        case = self.cases.get(case_id)
        if case is None:
            raise GovernanceError(404, "CASE_NOT_FOUND", "no such case")
        if expected_version is not None and expected_version != case["version"]:
            raise GovernanceError(409, "VERSION_CONFLICT", f"case changed (version {case['version']})")
        case.update(fields)
        case["version"] += 1
        return case["version"]

    def decisions_conn(self, conn, case_id):
        return [d for d in self._decision_rows if d["case_id"] == case_id]

    def decisions(self, case_id):
        return self.decisions_conn(None, case_id)

    def insert_decision(self, conn, row):
        if row["kind"] == "review" and row["decision"] in FINAL and any(
                d["case_id"] == row["case_id"] and d["reviewer_id"] == row["reviewer_id"]
                and d["kind"] == "review" and d["decision"] in FINAL for d in self._decision_rows):
            raise UniqueViolation("one final review per reviewer per case")
        self.ids["decision"] += 1
        self._decision_rows.append({**row, "decision_id": self.ids["decision"],
                               "reviewed_at": datetime.now(timezone.utc)})
        return self.ids["decision"]

    # ---- publication
    def insert_change(self, conn, row):
        change_id = self.next_id(conn, "change_seq", "CHG")
        self.changes[change_id] = {
            "change_id": change_id, "case_id": row["case_id"], "passage_key": row["passage_key"],
            "product": row["product"], "proposed_by": row["proposed_by"], "source_owner": row["source_owner"],
            "source_version": row["source_version"], "new_version": row["new_version"],
            "new_content": row["new_content"], "new_claim_value": row["new_claim_value"],
            "new_content_sha256": row["new_content_sha256"], "status": row["status"], "index_version": None,
            "evaluation_ref": None, "rollback_ref": None,
        }
        return change_id

    def change(self, change_id, conn=None, lock=False):
        return self.changes.get(change_id)

    def list_changes(self):
        return list(self.changes.values())

    def update_change(self, conn, change_id, fields):
        self.changes[change_id].update(fields)

    def approvals(self, change_id, conn=None):
        return [a for a in self._approval_rows if a["change_id"] == change_id]

    def insert_approval(self, conn, row):
        if any(a["change_id"] == row["change_id"] and a["approver_role"] == row["approver_role"] for a in self._approval_rows):
            raise UniqueViolation("one approval per role per change")
        self._approval_rows.append({**row, "decided_at": datetime.now(timezone.utc)})

    def metrics(self):
        return {}


def build_store() -> tuple[FakeStore, HashingEmbeddings]:
    """A fake store seeded the way ingestion seeds it, plus the reviewer directory."""
    store = FakeStore()
    embedder = HashingEmbeddings(1536)
    corpus = load_corpus(str(FIXTURES / "product_information_corpus.json"))
    for doc in corpus["documents"]:
        for section in doc["sections"]:
            chunks = chunk_text(section["content"])
            for index, (text, vector) in enumerate(zip(chunks, embedder.embed_documents(chunks))):
                store._kb_rows.append({
                    "id": len(store._kb_rows) + 1, "passage_key": section["passage_key"], "version": 1,
                    "chunk_index": index, "product": doc["product"], "topic": section["topic"],
                    "claim_value": section["claim_value"], "heading": section["heading"], "content": text,
                    "source_doc": doc["source_doc"], "source_owner": doc["owner"], "origin": "label",
                    "status": "active", "change_id": None, "index_version": 1,
                    "embedding_model": "local-hash-1536", "content_sha256": "", "embedding": vector,
                })
    reviewers = json.loads((FIXTURES / "reviewers.json").read_text(encoding="utf-8"))["reviewers"]
    for row in reviewers:
        store.seed_reviewer(None, row)
    return store, embedder


def make_deps(store, embedder=None, audit=None, **flag_overrides) -> Deps:
    flags = load_flags({})
    flags.update(flag_overrides)
    return Deps(
        settings=SimpleNamespace(service_name="data-plane", identity_secret="unit-identity-secret-0123456789abcdef",
                                 environment="development", demo_identity_enabled=True, token_ttl_seconds=3600,
                                 low_confidence_threshold=0.22, min_evidence_coverage=0.5, conflict_min_score=0.15,
                                 service_secret="unit-service-secret-0123456789abcdef", duplicate_window_days=90,
                                 embedding_model_id="local-hash-1536", embedding_dimensions=1536),
        flags=flags, store=store, audit=audit or FakeAudit(),
        embedder=embedder or HashingEmbeddings(1536), answerer=ExtractiveAnswerer(),
        thresholds=Thresholds(), control=None,
    )
