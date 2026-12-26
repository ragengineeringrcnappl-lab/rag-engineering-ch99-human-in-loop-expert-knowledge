-- Chapter 99 schema. Idempotent: safe to run on every deploy (see app/db/migrate.py).
-- Four schemas keep ownership clear:
--   kb      approved product information (versioned passages, pgvector embeddings)
--   review  reviewers, cases, reviewer decisions, publication changes and approvals
--   audit   append-only evidence of every decision (no question text, no rationale text)
-- All sample content is SYNTHETIC. This schema is not a medical record system.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS kb;
CREATE SCHEMA IF NOT EXISTS review;
CREATE SCHEMA IF NOT EXISTS audit;

-- ---------- knowledge base -----------------------------------------------
-- A passage_key is a stable identifier for one approved statement. Each correction creates a new
-- version. Only rows with status 'active' are retrievable. Corrections enter this table only at
-- publication time, so an unapproved correction never reaches the production index.
CREATE TABLE IF NOT EXISTS kb.passages (
    id               BIGSERIAL PRIMARY KEY,
    passage_key      TEXT NOT NULL,
    version          INT NOT NULL CHECK (version >= 1),
    chunk_index      INT NOT NULL DEFAULT 0 CHECK (chunk_index >= 0),
    product          TEXT NOT NULL,
    topic            TEXT NOT NULL,
    claim_value      TEXT NOT NULL,
    heading          TEXT NOT NULL,
    content          TEXT NOT NULL,
    source_doc       TEXT NOT NULL,
    source_owner     TEXT NOT NULL,
    origin           TEXT NOT NULL CHECK (origin IN ('label', 'expert_correction')),
    status           TEXT NOT NULL CHECK (status IN ('active', 'superseded', 'withdrawn')),
    change_id        TEXT,
    index_version    INT NOT NULL,
    embedding_model  TEXT NOT NULL,
    content_sha256   TEXT NOT NULL,
    embedding        vector(1536) NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (passage_key, version, chunk_index)
);
-- At most one active version of each chunk of a passage.
CREATE UNIQUE INDEX IF NOT EXISTS passages_one_active
    ON kb.passages (passage_key, chunk_index) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS passages_product_status ON kb.passages (product, status);
CREATE INDEX IF NOT EXISTS passages_embedding_hnsw ON kb.passages USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS kb.index_state (
    id             INT PRIMARY KEY CHECK (id = 1),
    index_version  INT NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO kb.index_state (id, index_version) VALUES (1, 1) ON CONFLICT (id) DO NOTHING;

CREATE SEQUENCE IF NOT EXISTS review.case_seq START 1;
CREATE SEQUENCE IF NOT EXISTS review.change_seq START 1;

-- ---------- reviewers ------------------------------------------------------
CREATE TABLE IF NOT EXISTS review.reviewers (
    reviewer_id       TEXT PRIMARY KEY,
    display_name      TEXT NOT NULL,
    roles             TEXT[] NOT NULL,
    expertise         TEXT[] NOT NULL DEFAULT '{}',        -- queues this reviewer may take
    conflict_products TEXT[] NOT NULL DEFAULT '{}',        -- conflict-of-interest products
    capacity          INT NOT NULL DEFAULT 5 CHECK (capacity >= 0),
    active            BOOLEAN NOT NULL DEFAULT true,
    synthetic         BOOLEAN NOT NULL DEFAULT true,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------- review cases ---------------------------------------------------
CREATE TABLE IF NOT EXISTS review.cases (
    case_id             TEXT PRIMARY KEY,
    workflow_id         TEXT NOT NULL,
    query_redacted      TEXT NOT NULL,
    question_sha256     TEXT NOT NULL,
    normalized_key      TEXT NOT NULL,
    product             TEXT NOT NULL,
    requester_id        TEXT NOT NULL,
    draft_answer        TEXT NOT NULL,
    evidence            JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_keys       TEXT[] NOT NULL DEFAULT '{}',
    uncertainty_reason  TEXT NOT NULL,
    triggers            TEXT[] NOT NULL,
    risk_tier           TEXT NOT NULL CHECK (risk_tier IN ('low', 'high')),
    queue               TEXT NOT NULL,
    priority            INT NOT NULL CHECK (priority BETWEEN 1 AND 3),
    required_reviews    INT NOT NULL CHECK (required_reviews IN (1, 2)),
    pii_redacted        BOOLEAN NOT NULL DEFAULT false,
    assigned_reviewer   TEXT REFERENCES review.reviewers(reviewer_id),
    status              TEXT NOT NULL CHECK (status IN (
                            'open', 'in_review', 'awaiting_second_review', 'awaiting_adjudication',
                            'awaiting_evidence', 'closed_accepted', 'closed_amended', 'closed_rejected',
                            'publication_pending', 'published', 'withdrawn')),
    duplicate_of        TEXT,
    final_decision      TEXT,
    final_correction    TEXT,
    final_claim_value   TEXT,
    final_source_ref    TEXT,
    final_consent       TEXT,
    version             INT NOT NULL DEFAULT 1,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    first_reviewed_at   TIMESTAMPTZ,
    closed_at           TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS cases_queue_status ON review.cases (queue, status);
CREATE INDEX IF NOT EXISTS cases_normalized ON review.cases (normalized_key, product);

-- Append-only reviewer decisions. One final review per reviewer per case.
CREATE TABLE IF NOT EXISTS review.decisions (
    decision_id      BIGSERIAL PRIMARY KEY,
    case_id          TEXT NOT NULL REFERENCES review.cases(case_id),
    reviewer_id      TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('review', 'adjudication')),
    decision         TEXT NOT NULL CHECK (decision IN ('accept', 'amend', 'reject', 'request_evidence', 'escalate')),
    correction       TEXT,
    claim_value      TEXT,
    rationale        TEXT NOT NULL,
    source_reference TEXT,
    consent_scope    TEXT NOT NULL CHECK (consent_scope IN ('case_only', 'reusable')),
    reviewed_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS decisions_one_final_per_reviewer
    ON review.decisions (case_id, reviewer_id)
    WHERE kind = 'review' AND decision IN ('accept', 'amend', 'reject');

-- ---------- publication (controlled release of corrections) ------------------
CREATE TABLE IF NOT EXISTS review.changes (
    change_id        TEXT PRIMARY KEY,
    case_id          TEXT NOT NULL REFERENCES review.cases(case_id),
    passage_key      TEXT NOT NULL,
    product          TEXT NOT NULL,
    proposed_by      TEXT NOT NULL,
    source_owner     TEXT NOT NULL,
    source_version   INT NOT NULL,
    new_version      INT NOT NULL,
    new_content      TEXT NOT NULL,
    new_claim_value  TEXT NOT NULL,
    new_content_sha256 TEXT NOT NULL,
    index_version    INT,
    evaluation_ref   TEXT,
    rollback_ref     TEXT,
    status           TEXT NOT NULL CHECK (status IN (
                         'pending_approval', 'approved', 'rejected', 'eval_failed', 'published', 'rolled_back')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Append-only approvals. One approval per role per change (dual approval).
CREATE TABLE IF NOT EXISTS review.approvals (
    approval_id   BIGSERIAL PRIMARY KEY,
    change_id     TEXT NOT NULL REFERENCES review.changes(change_id),
    approver_id   TEXT NOT NULL,
    approver_role TEXT NOT NULL CHECK (approver_role IN ('source_owner', 'compliance_approver')),
    decision      TEXT NOT NULL CHECK (decision IN ('approve', 'reject')),
    rationale     TEXT NOT NULL DEFAULT '',
    decided_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (change_id, approver_role)
);

-- ---------- audit (append-only evidence) -------------------------------------
CREATE TABLE IF NOT EXISTS audit.events (
    id              BIGSERIAL PRIMARY KEY,
    service         TEXT NOT NULL,
    action          TEXT NOT NULL,
    resource        TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    actor_id        TEXT,
    actor_roles     TEXT[] NOT NULL DEFAULT '{}',
    request_id      TEXT,
    reason_code     TEXT,
    question_sha256 TEXT,
    event_time      TIMESTAMPTZ NOT NULL DEFAULT now(),
    detail          JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE OR REPLACE FUNCTION audit.reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'append-only table: % is not allowed on %', TG_OP, TG_TABLE_NAME;
END;
$$;

DROP TRIGGER IF EXISTS audit_append_only ON audit.events;
CREATE TRIGGER audit_append_only
    BEFORE UPDATE OR DELETE ON audit.events
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();

DROP TRIGGER IF EXISTS decisions_append_only ON review.decisions;
CREATE TRIGGER decisions_append_only
    BEFORE UPDATE OR DELETE ON review.decisions
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();

DROP TRIGGER IF EXISTS approvals_append_only ON review.approvals;
CREATE TRIGGER approvals_append_only
    BEFORE UPDATE OR DELETE ON review.approvals
    FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation();
