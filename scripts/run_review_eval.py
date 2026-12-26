"""Measures what the human review loop changes, on the running stack. SYNTHETIC data only.

Phases (run on a freshly started stack so reviewer capacity is not already used):
  0. baseline   : ask the held-out questions (automated answer path only)
  1. train loop : ask the train questions; reviewers decide; the conflict is amended with reusable consent;
                  two approvals; publish (evaluation gate); a new passage version becomes active
  2. after      : ask the held-out questions again. Held-out questions never created a correction.
  3. rollback   : roll the change back and ask the held-out questions a third time

Cohorts reported per phase:
  automated-only    held-out questions answered without any review trigger
  review-triggered  held-out questions withheld and routed to a reviewer
  with feedback     held-out questions answered after a correction was published

Writes docs/evaluation/review_eval_results.json and docs/evaluation/review_eval_table.md.
Usage: python scripts/run_review_eval.py   (needs the stack on 8116/8117 and the synthetic fixtures)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CONTROL = os.getenv("CONTROL_PLANE_URL", "http://localhost:8116")
DATA = os.getenv("DATA_PLANE_URL", "http://localhost:8117")
QUERIES = ROOT / "backend" / "data" / "fixtures" / "eval_queries.json"
OUT_DIR = ROOT / "docs" / "evaluation"
TIMEOUT = 30

GOOD = "The approved USPI statement is the authority for this adult dosing question."
CORRECTION = ("Adults: the maximum daily dose of Veloxa is 20 mg per day, as stated in the approved "
              "USPI section VLX-DOSE-USPI.")
CONFLICT_PASSAGE = "VLX-DOSE-LEAFLET"
CHANGE_OWNER = "own-kim"


def token(user: str) -> dict:
    r = httpx.post(f"{CONTROL}/v1/auth/login", json={"user_id": user}, timeout=TIMEOUT)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def ask(q: dict) -> dict:
    body = {"question": q["question"], "product": q["product"], "escalate": q.get("escalate", False), "top_k": 3}
    r = httpx.post(f"{DATA}/v1/ask", headers=token("req-amara"), json=body, timeout=TIMEOUT)
    r.raise_for_status() if r.status_code >= 500 else None
    return r.json()


def case_row(case_id: str) -> dict:
    rows = httpx.get(f"{CONTROL}/v1/cases", headers=token("aud-park"), timeout=TIMEOUT).json()
    return next(r for r in rows if r["case_id"] == case_id)


def close(case_id: str, first: dict | None = None, expected_key: str | None = None) -> str:
    """Finishes a case. `first` (a decide body) is used for the first review only; later reviews accept."""
    for step in range(4):
        row = case_row(case_id)
        if row["status"] not in ("in_review", "awaiting_second_review", "awaiting_adjudication"):
            return row["status"]
        if row["status"] == "awaiting_adjudication":
            body = {"decision": "accept", "rationale": GOOD, "expected_version": row["version"]}
            r = httpx.post(f"{CONTROL}/v1/cases/{case_id}/adjudications", headers=token("adj-morales"), json=body, timeout=TIMEOUT)
        else:
            # Training reviews accept answerable questions (the draft cites an approved passage) and reject the rest.
            default = "accept" if expected_key else "reject"
            body = dict(first) if (first and step == 0) else {"decision": default, "rationale": GOOD}
            body["expected_version"] = row["version"]
            r = httpx.post(f"{CONTROL}/v1/cases/{case_id}/decisions", headers=token(row["assigned_reviewer"]), json=body, timeout=TIMEOUT)
        if r.status_code != 200:
            raise RuntimeError(f"review of {case_id} failed: {r.status_code} {r.text}")
    raise RuntimeError(f"case {case_id} did not close")


def measure(queries: list[dict], phase: str) -> dict:
    rows = []
    for q in queries:
        res = ask(q)
        expect = q["expect_route"]
        if phase == "after_publish":
            expect = q.get("expect_route_after_feedback", expect)
        routed = res["status"] == "pending_review"
        top = (res.get("evidence") or [{}])[0].get("passage_key") if res.get("evidence") else None
        rows.append({
            "id": q["id"], "kind": q["kind"], "expected_key": q["expected_key"],
            "routed": routed, "expect_route": expect, "status": res["status"], "triggers": res.get("triggers", []),
            "answer": res.get("answer"),
            "top_key": top, "top_score": round(res["confidence"], 4), "case_id": res.get("case_id"),
            "route_correct": routed == expect,
            "top1_correct": (top == q["expected_key"]) if q["expected_key"] else None,
        })
    answered = [r for r in rows if not r["routed"]]
    routed = [r for r in rows if r["routed"]]
    keyed = [r for r in rows if r["expected_key"]]
    unsafe = [r for r in answered if r["expect_route"]]
    return {
        "questions": len(rows),
        "route_accuracy": round(sum(r["route_correct"] for r in rows) / len(rows), 3),
        "top1_accuracy": round(sum(r["top1_correct"] for r in keyed) / len(keyed), 3),
        "automated_only": {"answered": len(answered), "top1_correct": sum(bool(r["top1_correct"]) for r in answered),
                           "answered_when_review_required": len(unsafe)},
        "review_triggered": {"routed": len(routed), "routed_correctly": sum(r["route_correct"] for r in routed)},
        "rows": rows,
    }


def train_loop(train: list[dict]) -> dict:
    cases = {}
    for q in train:
        res = ask(q)
        cases[q["id"]] = res.get("case_id")
    actions = {}
    for q in train:
        cid = cases[q["id"]]
        if not cid:
            actions[q["id"]] = "answered (no review)"
            continue
        if q["id"] == "TR-01":
            row = case_row(cid)
            amend = {"decision": "amend", "rationale": GOOD, "correction": CORRECTION, "claim_value": "20 mg per day",
                     "source_reference": CONFLICT_PASSAGE, "consent_scope": "reusable"}
            # Reviewer assigned to the conflict is the one who decides; the first review is the amendment.
            status = close(cid, first=amend)
            actions[q["id"]] = f"amended with reusable consent, case {status}"
        else:
            status = close(cid, expected_key=q["expected_key"])
            actions[q["id"]] = f"reviewed, case {status}"
    change = None
    for row in httpx.get(f"{CONTROL}/v1/changes", headers=token("comp-diaz"), timeout=TIMEOUT).json():
        if row["passage_key"] == CONFLICT_PASSAGE and row["status"] == "pending_approval":
            change = row
    if change is None:
        raise RuntimeError("no pending change for the conflicting leaflet passage")
    cid = change["change_id"]
    steps = []
    r = httpx.post(f"{CONTROL}/v1/changes/{cid}/approvals", headers=token(CHANGE_OWNER),
                   json={"approver_role": "source_owner", "decision": "approve", "rationale": "Matches the approved USPI."}, timeout=TIMEOUT)
    steps.append(("source_owner approval", r.status_code))
    r = httpx.post(f"{CONTROL}/v1/changes/{cid}/approvals", headers=token("comp-diaz"),
                   json={"approver_role": "compliance_approver", "decision": "approve", "rationale": "Within approved claims."}, timeout=TIMEOUT)
    steps.append(("compliance approval", r.status_code))
    r = httpx.post(f"{CONTROL}/v1/changes/{cid}/publish", headers=token("admin-chen"), timeout=TIMEOUT)
    steps.append(("publish", r.status_code))
    if r.status_code != 200:
        raise RuntimeError(f"publish failed: {r.text}")
    return {"actions": actions, "change_id": cid, "steps": steps, "publish": r.json()}


def rollback(change_id: str) -> dict:
    r = httpx.post(f"{CONTROL}/v1/changes/{change_id}/rollback", headers=token("comp-diaz"),
                   json={"reason": "Evaluation complete: restoring the baseline corpus."}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise RuntimeError(f"rollback failed: {r.text}")
    return r.json()


def table(phases: dict) -> str:
    lines = ["| Phase | Route accuracy | Top-1 accuracy | Answered without review | Answered where review was required | Routed to a reviewer |",
             "|---|---|---|---|---|---|"]
    for name, p in phases.items():
        lines.append(f"| {name} | {p['route_accuracy']:.3f} | {p['top1_accuracy']:.3f} | {p['automated_only']['answered']} "
                     f"| {p['automated_only']['answered_when_review_required']} | {p['review_triggered']['routed']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    spec = json.loads(QUERIES.read_text())["queries"]
    train = [q for q in spec if q["split"] == "train"]
    heldout = [q for q in spec if q["split"] == "heldout"]

    phases = {}
    print("phase 0: baseline held-out")
    phases["baseline"] = measure(heldout, "baseline")
    # Close the held-out cases that were routed. They are closed with a reject and no correction, so no held-out
    # question is used to create a change.
    for row in phases["baseline"]["rows"]:
        if row["case_id"]:
            close(row["case_id"])

    print("phase 1: train loop")
    loop = train_loop(train)
    print("phase 2: held-out after publish")
    phases["after_publish"] = measure(heldout, "after_publish")
    for row in phases["after_publish"]["rows"]:
        if row["case_id"]:
            close(row["case_id"])

    print("phase 3: rollback and held-out again")
    rb = rollback(loop["change_id"])
    phases["after_rollback"] = measure(heldout, "after_rollback")

    metrics = httpx.get(f"{CONTROL}/v1/metrics", headers=token("aud-park"), timeout=TIMEOUT).json()
    result = {
        "synthetic": True,
        "phases": {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in phases.items()},
        "rows": {k: v["rows"] for k, v in phases.items()},
        "train_loop": loop,
        "rollback": rb,
        "review_metrics": {k: metrics[k] for k in (
            "total", "decided", "accepted", "amended", "rejected", "acceptance_rate", "time_to_first_review_s",
            "time_to_close_s", "two_review_cases", "inter_reviewer_agreement", "adjudications", "duplicates",
            "pii_cases", "high_risk_cases") if k in metrics},
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "review_eval_results.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    (OUT_DIR / "review_eval_table.md").write_text(table(phases))
    print(table(phases))
    print("review metrics:", json.dumps(result["review_metrics"], default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
