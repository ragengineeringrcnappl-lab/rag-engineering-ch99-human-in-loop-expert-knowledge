# Evaluation report: what the human review loop changes

Status: measured on the local compose stack with the synthetic fixtures. Reproduce with
`python scripts/run_review_eval.py` on a freshly started stack (`docker compose down -v && docker compose up -d --build`).
Raw output: `docs/evaluation/review_eval_results.json`. Table: `docs/evaluation/review_eval_table.md`.

## Design

- Train split (6 questions, `backend/data/fixtures/eval_queries.json`) drives the reviewer and publication loop.
- Held-out split (12 questions) is never used to create a correction. It is used only to measure.
- Phases: baseline held-out; train loop (reviewers decide, the conflicting leaflet passage is amended with reusable
  consent, source owner and compliance approve, publish through the evaluation gate); held-out after publish; rollback;
  held-out again.
- Cohorts: automated-only (answered without a trigger), review-triggered (withheld and routed), with feedback (answered
  after the published correction).

## Results (measured)

| Phase | Route accuracy | Top-1 accuracy | Answered without review | Answered where review was required | Routed to a reviewer |
|---|---|---|---|---|---|
| baseline | 1.000 | 1.000 | 5 | 0 | 7 |
| after publish | 1.000 | 1.000 | 6 | 0 | 6 |
| after rollback | 1.000 | 1.000 | 5 | 0 | 7 |

Top-1 accuracy is over the 10 held-out questions with an expected passage. Route accuracy is over all 12.

Compared with the baseline option (answer everything, no review path), the same 12 questions would produce 12 answers,
of which 7 should have been withheld. The chosen design withholds those 7 at baseline.

Review-loop metrics from `/v1/metrics` after the run: 24 cases opened, 17 decided (1 accept, 1 amend, 15 reject),
acceptance rate 5.9 %, mean time to first review 0.3 s, 10 two-review cases with 100 % agreement, 0 adjudications,
14 recurring questions linked to earlier cases, 0 PII removals, 13 high-risk cases.

The train loop itself: the conflict case (TR-01) was amended with reusable consent; the source owner and compliance
approved; the gate passed; publish created passage version 2 of `VLX-DOSE-LEAFLET`. Rollback restored version 1 and
created index version 3.

## What changed after publication

- HO-01 ("What is the max daily dose for adults taking Veloxa?") was routed at baseline because two claims conflicted
  (20 mg versus 15 mg per day). After the reviewed correction was published, the answer is produced from the corrected
  passage: "The maximum daily dose of Veloxa for adults is 20 mg taken once each morning." It is no longer routed.
- The expectation for HO-01 changes after feedback in the fixture (`expect_route_after_feedback: false`). This is
  deliberate: the conflict the route was protecting against no longer exists. The baseline expectation is unchanged.
- The routed count fell from 7 to 6, so one fewer case needed a human.

## Honest reading

- The held-out set is small (12) and the baseline is already near-perfect on top-1 for this synthetic corpus. The
  measured lift is one fewer routed case and one conflict resolved. It does not show a general accuracy gain.
- Acceptance rate (5.9 %) and agreement (100 %) come from scripted reviews, not from human reviewers. The script rejects
  held-out drafts on purpose so that no held-out answer is endorsed. Agreement of 100 % on rejections is not evidence
  of reviewer reliability.
- Time to first review (0.3 s) reflects automated clicks. It is not a human latency measure.
- The offline embedder is lexical. Retrieval success here reflects the synthetic wording. Real paraphrases need the Azure
  embedding path (`FF_AZURE_EMBEDDINGS_ENABLED`), which was not evaluated.
- Thresholds (`LOW_CONFIDENCE_THRESHOLD` 0.22, `MIN_EVIDENCE_COVERAGE` 0.5, `CONFLICT_MIN_SCORE` 0.15) were chosen on
  the train split. The held-out split was used to check them, not to tune them. Both splits are tiny.
- Live-stack recovery check: with `control-plane` stopped, a routed question returned HTTP 503 `review_unavailable`
  with `answer: null`. After restart the same kind of question was routed again.
