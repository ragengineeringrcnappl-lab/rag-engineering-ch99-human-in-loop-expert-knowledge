# Chapter 99: Human-in-the-Loop RAG and Expert Knowledge Operations

A retrieval-augmented answer service for pharmaceutical medical information with a human review loop. Answers come only
from approved passages. Low confidence, source conflicts, high-risk topics and escalations are withheld and routed to a
qualified reviewer. Reviewed corrections become new, versioned passages after dual approval and an evaluation gate, and
can be rolled back.

> **SYNTHETIC DATA ONLY. NOT MEDICAL ADVICE.** The products (Veloxa, Nerolin, Pulmora), documents and people are invented.
> Every answer is labelled synthetic.

## Quick start

```bash
cp .env.example .env            # optional; defaults work for local use
docker compose up --build       # postgres, migrate, control-plane, data-plane, frontend
```

| Service | URL |
|---|---|
| UI (nginx) | http://localhost:8208 |
| Control plane (review, approvals, publication) | http://localhost:8116 (Swagger at `/docs`) |
| Data plane (ask, passages, status) | http://localhost:8117 (Swagger at `/docs`) |
| PostgreSQL 17 + pgvector | localhost:5448 (database `medinfo`, user `mi`) |

Sign in from the UI's identity selector. There are no passwords; demo identities come from
`backend/data/fixtures/identities.json`.

## Tests

```bash
docker compose --profile test run --rm tests     # 153 unit + 13 live tests against the running stack
```

Unit tests alone, outside Docker (Python 3.12+ with `backend/requirements.txt`):

```bash
cd backend && pytest -q                          # 153 passed; live tests skip unless LIVE_STACK=1
```

Live tests need a freshly started stack: they assume the reviewer capacity is free. Reset with
`docker compose down -v && docker compose up -d --build` before running them the first time.

## Evaluation and screenshots

```bash
python scripts/run_review_eval.py      # baseline -> train loop -> held-out after publish -> rollback
python scripts/take_screenshots.py     # Playwright; writes docs/screenshots/
```

Results: `docs/evaluation/evaluation-report.md` (numbers and caveats), `docs/evaluation/review_eval_results.json`.
Architecture decision: `docs/adr/ADR-001-split-planes-and-fail-closed-review.md`.

### Screenshots

| Ask: answer path | Ask: routed to review |
|---|---|
| ![Ask answered](docs/screenshots/01-ask-answered.png) | ![Ask routed](docs/screenshots/02-ask-routed-to-review.png) |
| **Review queue** | **Publications and versions** |
| ![Review queue](docs/screenshots/03-review-queue.png) | ![Publications](docs/screenshots/04-publications-versions.png) |
| **Metrics** | **Audit trail** |
| ![Metrics](docs/screenshots/05-metrics.png) | ![Audit](docs/screenshots/06-audit-trail.png) |
| **API reference** | **Knowledge Base: About** |
| ![API reference](docs/screenshots/07-api-reference.png) | ![About](docs/screenshots/08-kb-about.png) |
| **Check My Understanding** | |
| ![Check my understanding](docs/screenshots/09-check-my-understanding.png) | |

## API

Control plane (port 8116), prefix `/v1` unless noted:

- `GET /health`, `GET /v1/review-policy`, `POST /v1/auth/login` (demo, no password)
- `POST /v1/internal/cases` (service credentials; data plane opens a case)
- `GET /v1/reviewers`, `PATCH /v1/reviewers/{id}`
- `GET /v1/cases`, `GET /v1/cases/{id}`, `POST /v1/cases/{id}/claim`, `POST /v1/cases/{id}/decisions`,
  `POST /v1/cases/{id}/adjudications`
- `GET /v1/changes`, `GET /v1/changes/{id}`, `POST /v1/changes/{id}/approvals`, `POST /v1/changes/{id}/publish`,
  `POST /v1/changes/{id}/rollback`
- `GET /v1/passages`, `GET /v1/metrics`, `GET /v1/audit/events`

Data plane (port 8117):

- `GET /health`, `POST /v1/ask` (200 answered, 202 pending review, 503 review unavailable), `GET /v1/passages`,
  `GET /v1/status`

Every route is listed with summaries in Swagger and in the UI's API reference page.

## Knowledge Base (in the UI)

- **About this Project**, **Term Glossary**, **Tools & Frameworks**, **Explain the Code**: under Knowledge Base in the left menu.
- **Check My Understanding**: bottom of the left menu. Four topics with seven multiple-choice questions each.

## Feature flags

| Flag | Default | Effect |
|---|---|---|
| `FF_AZURE_EMBEDDINGS_ENABLED` | false | Azure OpenAI embeddings instead of the offline hashing embedder |
| `FF_AZURE_CHAT_ENABLED` | false | Azure OpenAI chat for drafting; the extractive answerer is the default |
| `FF_DUPLICATE_DETECTION_ENABLED` | true | Link repeated questions within `DUPLICATE_WINDOW_DAYS` |
| `FF_EVAL_GATE_ENABLED` | true | Refuse publication when the corrected passage does not answer its case |

## Azure

`deploy/azure/main.bicep` describes Container Apps, PostgreSQL flexible server and Azure OpenAI. It compiles with the
Bicep CLI (`bicep build`). It has not been deployed and has not been checked with `az deployment` (no Azure CLI in the
build environment).

## Limitations

- Synthetic data, two small splits (6 train, 12 held-out). Results are a demonstration, not a benchmark.
- The default embedder is lexical (hashing), so paraphrase handling is weak. Azure embeddings were not evaluated.
- Thresholds were calibrated on the train split only.
- Reviewer and approver logins are demo identities with no passwords. HMAC tokens are for this demo, not production.
- Both services share one PostgreSQL database.
- PII redaction is pattern-based (email, phone, patient ID, date of birth) and not validated against a PII corpus.
- Acceptance and agreement numbers come from scripted reviews, not human reviewers.
- A case whose eligible reviewers are all unavailable stays unassigned until capacity or expertise changes. It is shown
  as unassigned in the queue.
- Not medical advice. Nothing here has clinical or regulatory review.

## Layout

```
backend/app/agents/        one file per agent (identity, privacy, retrieval, evidence, answer, routing, review,
                           adjudication, feedback, publication, evaluation, recurrence, audit)
backend/app/workflows/     LangGraph answer and review graphs
backend/app/control_plane/ review, approval and publication API
backend/app/data_plane/    ask API
backend/app/db/            schema, migrations, store
backend/data/fixtures/     synthetic corpus, identities, reviewers, evaluation queries
backend/tests/             unit tests and live stack tests
frontend/                  React (Vite, plain CSS) UI served by nginx
scripts/                   evaluation loop and screenshot script
docs/                      ADR, evaluation report, screenshots
deploy/azure/              Bicep template (not deployed)
```
