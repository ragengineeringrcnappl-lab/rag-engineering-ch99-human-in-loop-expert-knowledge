// Knowledge-base content for the Knowledge Base menu and the Check My Understanding quizzes.
// Every product, document and person named here is synthetic.

export const ABOUT = {
  title: "About this Project",
  intro: "A human-in-the-loop RAG system for pharmaceutical medical information. Questions are answered from approved passages. " +
    "When evidence is weak, conflicting, high-risk or escalated, the answer is withheld and a qualified reviewer decides. " +
    "Reviewed corrections flow back into the knowledge base as new, versioned passages, after dual approval and an evaluation gate.",
  points: [
    "SYNTHETIC DATA ONLY. The products (Veloxa, Nerolin, Pulmora), documents and people are invented. Not medical advice.",
    "Every answer is labelled synthetic. Answers from expert-corrected passages say reviewed by a simulated expert.",
    "Two services: the data plane answers questions (LangGraph answer path). The control plane runs review, approval and publication (LangGraph review path).",
    "PostgreSQL 17 with pgvector stores passages, cases, decisions, changes and an append-only audit trail.",
    "Separation of duties: requesters cannot see the queue, reviewers cannot approve their own work, and conflicted reviewers are never assigned.",
    "Fail closed: if the control plane is unreachable, a routed question returns review_unavailable with no answer.",
  ],
};

export const GLOSSARY = [
  ["Passage", "A chunk of an approved document. Each passage has a passage_key, version, claim value and status."],
  ["Passage version", "A new copy of a passage created by an approved correction. Earlier versions are kept, not overwritten."],
  ["Grounding", "The answer is built only from retrieved passages, and each claim can be traced to evidence."],
  ["Retrieval", "Finding the most similar active passages to a question using embeddings and cosine distance in pgvector."],
  ["Embedding", "A vector that represents text so that similar texts are close. The offline default is a lexical hashing embedder."],
  ["Chunking", "Splitting a document into passages. RecursiveCharacterTextSplitter with 500 characters and 60 overlap."],
  ["Confidence", "The top retrieval score. Below 0.22 the system treats the answer as low confidence."],
  ["Evidence coverage", "Share of the question's content terms found in the best passage. Below 0.5 means evidence is insufficient."],
  ["Trigger", "A rule that withholds an answer: HIGH_RISK_TOPIC, USER_ESCALATION, SOURCE_CONFLICT, EVIDENCE_INSUFFICIENT or LOW_CONFIDENCE."],
  ["Source conflict", "Two passages for the same product and topic that state different claim values."],
  ["Queue", "Where a case waits: high_risk, user_escalation, source_conflict, evidence_gap or low_confidence."],
  ["Second review", "A second independent reviewer for high-risk and escalated cases. Both must agree or the case goes to adjudication."],
  ["Adjudication", "The medical lead decides when two reviewers disagree. The adjudicator is not a reviewer on the case."],
  ["Separation of duties", "No single person can propose, review, approve and publish the same change."],
  ["Reusable consent", "The reviewer permits a correction to be published. Case-only consent keeps the correction to that case."],
  ["Evaluation gate", "A check that the corrected passage ranks in the top 3 for its question with a score of at least 0.22 before publication."],
  ["Rollback", "Withdraws the published version, restores the previous version and re-indexes it."],
  ["Append-only audit", "Audit rows that database triggers refuse to update or delete."],
  ["Optimistic locking", "A write names the case version it read. A stale write returns 409 VERSION_CONFLICT."],
  ["Fail closed", "On an outage, the system withholds the answer instead of answering without review."],
];

export const TOOLS = [
  ["FastAPI and Pydantic v2", "Two HTTP services with typed request and response models and OpenAPI docs."],
  ["LangGraph", "State graphs for the answer path (identity, privacy, retrieve, assess, answer or route, audit) and the review path (load, plan, propose, persist, reroute, audit)."],
  ["LangChain", "Embeddings interface, RecursiveCharacterTextSplitter for chunking, and AzureChatOpenAI / AzureOpenAIEmbeddings behind feature flags."],
  ["PostgreSQL 17 + pgvector", "Relational state, HNSW vector index, partial unique index for active passages, and triggers for append-only tables."],
  ["psycopg 3 and psycopg_pool", "Database driver with a connection pool. Review transactions use one connection."],
  ["React, Vite and plain CSS", "Single-page UI. No chart library: metrics are CSS bars and animated counters."],
  ["nginx", "Serves the UI on 8208 and proxies /api/control and /api/data to the services."],
  ["Docker Compose", "Runs the stack: postgres, a one-shot migrate job, control-plane, data-plane and frontend."],
  ["pytest and httpx", "Unit tests with in-memory fakes, and live tests against the running stack."],
  ["Playwright", "Takes the screenshots in docs/screenshots."],
  ["Azure (planned)", "Bicep template in deploy/azure for Azure OpenAI and hosting. Not validated in this build."],
];

export const CODE = [
  ["backend/app/agents/", "One file per agent. Pure functions for each rule: identity, privacy, retrieval, evidence, answer, routing, review, adjudication, feedback, publication, evaluation, recurrence, audit."],
  ["backend/app/workflows/answer_graph.py", "LangGraph answer path. The route node calls the control plane over HTTP and fails closed on error."],
  ["backend/app/workflows/review_graph.py", "LangGraph review path. Runs inside one database transaction, so a failure rolls back the whole decision."],
  ["backend/app/control_plane/api.py", "Control-plane endpoints: cases, decisions, adjudication, changes, approvals, publish, rollback, metrics and audit."],
  ["backend/app/data_plane/api.py", "Data-plane endpoints: ask, passages and status. Starts the answer graph."],
  ["backend/app/db/schema.sql", "Schemas kb, review and audit. Triggers block UPDATE and DELETE on append-only tables."],
  ["backend/app/ingestion/", "Corpus validation, chunking and idempotent versioned ingestion."],
  ["backend/app/llm/", "Embedder (hashing offline, Azure behind a flag), extractive answerer, optional Azure chat, token budget."],
  ["backend/data/fixtures/", "Synthetic corpus, identities, reviewers and evaluation queries."],
  ["backend/tests/", "153 unit tests with fakes and 13 live tests against the stack (LIVE_STACK=1)."],
];

export const TOPICS = [
  {
    id: "review",
    title: "Review routing and separation of duties",
    questions: [
      { question: "Which triggers make the data plane withhold an answer?", options: ["Only low confidence", "Any of HIGH_RISK_TOPIC, USER_ESCALATION, SOURCE_CONFLICT, EVIDENCE_INSUFFICIENT or LOW_CONFIDENCE", "Only a missing product", "Any question longer than 500 characters"], answer: 1, explain: "Any single trigger withholds the answer and opens a case." },
      { question: "How many reviews does a high-risk case need?", options: ["One", "Two independent reviews", "Three", "None, the medical lead decides"], answer: 1, explain: "High-risk and escalated cases need two reviews. Disagreement goes to adjudication." },
      { question: "Which reviewer is never assigned to a case?", options: ["Any reviewer with spare capacity", "A reviewer who declared a conflict with the product", "The newest reviewer", "The reviewer with the most expertise"], answer: 1, explain: "Routing excludes conflicted reviewers, reviewers who already decided, and reviewers at capacity." },
      { question: "A reviewer already decided a case. Can they decide its second review?", options: ["Yes, if they have capacity", "No. Prior deciders are excluded from the second review", "Yes, if the medical lead agrees", "Only for low-risk cases"], answer: 1, explain: "Independence of the second review is enforced by routing." },
      { question: "What does the queue precedence put first?", options: ["low_confidence", "evidence_gap", "high_risk, then user_escalation", "source_conflict"], answer: 2, explain: "high_risk and user_escalation are priority 1. Source conflicts are priority 2." },
      { question: "Why does the system store the decision row and the case update in one transaction?", options: ["To make the UI faster", "So a failure cannot leave a half-recorded decision", "Because PostgreSQL requires it for JSON", "To avoid sending email"], answer: 1, explain: "The review graph runs in one transaction, so a crash rolls the whole decision back." },
      { question: "What does a stale decision return?", options: ["200 with the old version", "409 VERSION_CONFLICT", "202 pending", "500 internal error"], answer: 1, explain: "Each write names the case version it read. A stale write is refused with 409." },
    ],
  },
  {
    id: "grounding",
    title: "Answer grounding and the review triggers",
    questions: [
      { question: "What is the confidence threshold below which an answer is treated as low confidence?", options: ["0.05", "0.22", "0.50", "0.90"], answer: 1, explain: "The top retrieval score must be at least 0.22 to answer without review." },
      { question: "What minimum evidence coverage is required?", options: ["0.1", "0.5", "1.0", "Coverage is not checked"], answer: 1, explain: "Below 0.5 coverage the case is EVIDENCE_INSUFFICIENT." },
      { question: "When are two passages a source conflict?", options: ["Always when a product has two passages", "Same product and topic, different claim values, and both score at least 0.15", "When the question has a typo", "When the answer is longer than 500 characters"], answer: 1, explain: "The conflict rule compares claim values for the same product and topic." },
      { question: "What does the high-risk rule look at?", options: ["Any passage that mentions a risky word", "The best passage's topic (overdose, pregnancy, pediatric, contraindications) and risky keywords in the question", "The user's job title", "The length of the answer"], answer: 1, explain: "High-risk uses the best passage's topic, plus keywords in the question." },
      { question: "Why is an answer labelled synthetic?", options: ["For marketing", "So every output states it is synthetic data and not medical advice", "Because the model is small", "It is not labelled"], answer: 1, explain: "Every response carries the synthetic label and the review status." },
      { question: "What does the extractive answerer use?", options: ["A large language model only", "Sentences from the best approved passage, with a second sentence only when it overlaps the question", "A random passage", "The reviewer's text"], answer: 1, explain: "Offline mode answers only from approved text." },
      { question: "What does the review_status 'reviewed_by_simulated_expert' mean?", options: ["A real doctor reviewed it", "The top passage is an expert correction that was reviewed in the simulated workflow", "The answer is final medical advice", "The question was escalated to a regulator"], answer: 1, explain: "It marks answers based on expert-corrected synthetic passages. It is not a real clinical review." },
    ],
  },
  {
    id: "publication",
    title: "Knowledge-base versioning, approval and rollback",
    questions: [
      { question: "What must a correction have before it can be published?", options: ["A reviewer's signature only", "Reusable consent, dual approval, a passing evaluation gate and an explicit publish", "Nothing; it is published on decision", "Only a platform admin's click"], answer: 1, explain: "All four are enforced by the publication agent and the control plane." },
      { question: "Who must approve a change?", options: ["Any two reviewers", "The named source owner and a compliance approver", "The proposer and the medical lead", "Only the platform admin"], answer: 1, explain: "Dual approval with separation of duties." },
      { question: "Can the reviewer who decided the case approve the change?", options: ["Yes", "No. Deciders on the case and the proposer cannot approve", "Only with compliance's consent", "Only if they are a source owner"], answer: 1, explain: "Separation of duties blocks approval by the proposer and case deciders." },
      { question: "What does the evaluation gate check?", options: ["Spelling", "That the corrected passage ranks in the top 3 and scores at least 0.22 for its question", "The price of the product", "The reviewer's workload"], answer: 1, explain: "A correction that does not answer its case is refused with EVAL_GATE_FAILED." },
      { question: "What happens to the old passage version when a correction is published?", options: ["It is deleted", "It is superseded and kept for history", "It is merged with the new version", "It is copied to the audit log"], answer: 1, explain: "Versions are never overwritten. Old versions are superseded." },
      { question: "What does a rollback do?", options: ["Deletes the change", "Withdraws the new version, reactivates the previous one and re-indexes it", "Reverts the database to yesterday", "Re-runs the reviewers' decisions"], answer: 1, explain: "The previous version becomes the single active version again." },
      { question: "Why must a new version never reuse a withdrawn version number?", options: ["For speed", "So history stays unambiguous: every stored version of a passage is unique", "The database cannot count past 2", "Because the UI sorts by number"], answer: 1, explain: "The version number is the highest stored version plus one. A unique constraint enforces it." },
    ],
  },
  {
    id: "architecture",
    title: "Architecture, audit and reliability",
    questions: [
      { question: "Why are there two services?", options: ["To double the cost", "The data plane answers questions, the control plane owns review and publication, and each can be checked on its own", "One is for testing only", "The UI needs two backends"], answer: 1, explain: "Split responsibilities with a shared database." },
      { question: "What happens to a routed question if the control plane is down?", options: ["The answer is shown anyway", "The response is review_unavailable with no answer (fail closed)", "The question is dropped silently", "It is sent to a public chatbot"], answer: 1, explain: "Fail closed: no answer is released without review." },
      { question: "How is a question stored in the audit trail?", options: ["As plain text", "As a SHA-256 hash", "Not at all", "As an encrypted file on disk"], answer: 1, explain: "Audit records keep only a hash of the question and no rationale text." },
      { question: "What do the database triggers do on audit.events?", options: ["Compress it", "Refuse UPDATE and DELETE", "Copy it to the UI", "Delete rows older than 30 days"], answer: 1, explain: "The trigger raises an error, so the trail is append-only." },
      { question: "Which tables are append-only?", options: ["Only audit.events", "audit.events, review.decisions and review.approvals", "Every table", "No table"], answer: 1, explain: "Decisions and approvals are evidence, so they cannot be edited either." },
      { question: "Why is the answer path a LangGraph graph?", options: ["To store passages", "Each step is a named node with state, so each agent's decision is visible and testable", "It replaces PostgreSQL", "It renders the UI"], answer: 1, explain: "The graph makes the flow explicit: identity, privacy, retrieve, assess, answer or route, audit." },
      { question: "Why does the review path run inside one database transaction?", options: ["To use less memory", "So a failure rolls back the decision, the change and the routing together", "Because the UI requires it", "To avoid the audit trail"], answer: 1, explain: "Recovery is atomic: there is never a half-written review." },
    ],
  },
];
