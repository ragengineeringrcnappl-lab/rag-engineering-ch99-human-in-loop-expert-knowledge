"""One module per agent. Each agent has a single responsibility and a pure core that unit tests call directly.

    identity_agent     verifies bearer tokens and roles
    privacy_agent      redacts patient identifiers before any queue or log sees the text
    retrieval_agent    embeds the question and searches active approved passages
    evidence_agent     decides whether human review is required and why (triggers, risk, queue)
    answer_agent       drafts an answer from the retrieved passages (extractive or Azure chat)
    routing_agent      picks a reviewer by expertise, conflict of interest, workload and identity
    review_agent       applies a reviewer decision to a case (state machine, second review)
    adjudication_agent resolves conflicting reviewer decisions; never last-write-wins
    feedback_agent     turns an accepted, consented correction into a new passage version
    publication_agent  proposes, approves (separation of duties), publishes and rolls back changes
    evaluation_agent   gate that must pass before a correction can enter the production index
    recurrence_agent   detects duplicate cases and recurring answer defects
    audit_agent        writes append-only audit events without question or rationale text
"""
