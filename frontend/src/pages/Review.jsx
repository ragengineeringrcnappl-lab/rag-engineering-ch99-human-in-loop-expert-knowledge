import React, { useEffect, useState } from "react";
import { control } from "../api.js";

const DECISIONS = ["accept", "amend", "reject", "request_evidence", "escalate"];

export default function Review({ session, can }) {
  const token = session?.access_token;
  const [cases, setCases] = useState([]);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [msg, setMsg] = useState(null);
  const [form, setForm] = useState({ decision: "accept", rationale: "", correction: "", claim_value: "", source_reference: "", consent_scope: "case_only" });

  async function refresh() {
    if (!token) return;
    const res = await control.cases(token);
    setCases(res.ok ? res.data : []);
  }
  useEffect(() => { refresh(); }, [token]);

  async function open(id) {
    setSelected(id); setMsg(null);
    const res = await control.caseDetail(token, id);
    setDetail(res.ok ? res.data : { error: res.data?.detail || "not visible to you" });
  }

  async function claim() {
    const res = await control.claim(token, selected);
    setMsg(res.ok ? { ok: true, text: `Claimed ${selected}.` } : { ok: false, text: res.data?.detail?.message || "claim refused" });
    await open(selected); refresh();
  }

  async function submit(e) {
    e.preventDefault();
    const isAdjudication = detail.status === "awaiting_adjudication";
    const body = { ...form, expected_version: detail.version };
    if (form.decision !== "amend") { delete body.correction; delete body.claim_value; delete body.source_reference; body.consent_scope = "case_only"; }
    const res = isAdjudication
      ? await control.adjudicate(token, selected, body)
      : await control.decide(token, selected, body);
    if (res.ok) {
      setMsg({ ok: true, text: `Recorded. Status now ${res.data.status}${res.data.change_id ? `, change ${res.data.change_id} created` : ""}.` });
    } else {
      setMsg({ ok: false, text: res.data?.detail?.message || res.data?.detail || "decision refused" });
    }
    await open(selected); refresh();
  }

  if (!session) return <p>Sign in first.</p>;

  const reviewerView = can("medical_reviewer", "adjudicator");
  const canDecide = detail && detail.assigned_reviewer === session.subject_id;
  const canAdjudicate = detail && detail.status === "awaiting_adjudication" && can("adjudicator");

  return (
    <>
      <h1>Review queue</h1>
      <p className="lead">Cases are routed automatically. Reviewers only see cases assigned to them. The reviewer who decided first
        cannot decide the second review; conflicted reviewers are never assigned.</p>
      {!reviewerView && <div className="synthetic">Signed in as a requester: the queue is visible to reviewers only.</div>}

      <div className="grid2">
        <div className="card">
          <table>
            <thead><tr><th>Case</th><th>Queue</th><th>Status</th><th>Reviewer</th></tr></thead>
            <tbody>
              {cases.map((c) => (
                <tr key={c.case_id} className={`row ${selected === c.case_id ? "sel" : ""}`} onClick={() => open(c.case_id)}>
                  <td><code>{c.case_id}</code>{c.duplicate_of && <span className="badge">dup</span>}</td>
                  <td>{c.queue}<br /><span className="badge">P{c.priority}</span></td>
                  <td>{c.status}</td>
                  <td>{c.assigned_reviewer || <span className="badge warn">unassigned</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {cases.length === 0 && <p className="lead">No cases visible to this identity.</p>}
        </div>

        <div className="card">
          {!detail && <p className="lead">Select a case.</p>}
          {detail?.error && <div className="msg err">{detail.error}</div>}
          {detail && !detail.error && (
            <>
              <h2 style={{ marginTop: 0 }}><code>{detail.case_id}</code> · {detail.product}</h2>
              <div>
                <span className="badge">{detail.status}</span>
                <span className={`badge ${detail.risk_tier === "high" ? "high" : ""}`}>{detail.risk_tier} risk</span>
                <span className="badge">{detail.required_reviews} review(s) required</span>
                {detail.pii_redacted && <span className="badge ok">PII removed</span>}
              </div>
              <p><strong>Triggers:</strong> {detail.triggers.join(", ") || "none"}</p>
              <p className="lead">{detail.uncertainty_reason}</p>
              <h2>Redacted question</h2><div className="card">{detail.query_redacted}</div>
              <h2>Draft answer (withheld)</h2><div className="card">{detail.draft_answer || "no draft"}</div>
              <h2>Evidence</h2>
              {detail.evidence.map((e) => (
                <div key={`${e.passage_key}-${e.version}`} className="card" style={{ padding: 10 }}>
                  <code>{e.passage_key}</code> v{e.version} · {e.heading}
                  <div className="lead" style={{ margin: "4px 0 0" }}>{e.content}</div>
                </div>
              ))}
              {detail.conflicting_passages.length > 0 && <p>Conflicting passages: {detail.conflicting_passages.join(", ")}</p>}
              <h2>Decisions so far</h2>
              {detail.decisions.length === 0 ? <p className="lead">None yet.</p> : (
                <ul>{detail.decisions.map((d) => <li key={d.decision_id}>{d.kind} · {d.reviewer_id}: {d.decision}</li>)}</ul>
              )}

              {msg && <div className={`msg ${msg.ok ? "ok" : "err"}`}>{msg.text}</div>}

              {!detail.assigned_reviewer && can("medical_reviewer") && detail.status !== "closed" && (
                <button className="primary" onClick={claim}>Claim this case</button>
              )}

              {(canDecide || canAdjudicate) && (
                <form onSubmit={submit} style={{ marginTop: 12 }}>
                  <h2>{canAdjudicate ? "Adjudication (medical lead)" : "Your review"}</h2>
                  <select value={form.decision} onChange={(e) => setForm({ ...form, decision: e.target.value })} aria-label="decision">
                    {DECISIONS.filter((d) => !(canAdjudicate && d === "escalate")).map((d) => <option key={d}>{d}</option>)}
                  </select>
                  <textarea style={{ marginTop: 8 }} placeholder="Rationale (at least 10 characters, no patient identifiers)" value={form.rationale}
                    onChange={(e) => setForm({ ...form, rationale: e.target.value })} aria-label="rationale" />
                  {form.decision === "amend" && (
                    <>
                      <textarea style={{ marginTop: 8 }} placeholder="Corrected text (at least 20 characters). Cite the approved section." value={form.correction}
                        onChange={(e) => setForm({ ...form, correction: e.target.value })} aria-label="correction" />
                      <div style={{ display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                        <input placeholder="claim value, e.g. 20 mg per day" value={form.claim_value} onChange={(e) => setForm({ ...form, claim_value: e.target.value })} />
                        <select value={form.source_reference} onChange={(e) => setForm({ ...form, source_reference: e.target.value })} aria-label="source reference">
                          <option value="">Passage being corrected…</option>
                          {[...new Set(detail.evidence.map((e) => e.passage_key))].map((k) => <option key={k}>{k}</option>)}
                        </select>
                        <select value={form.consent_scope} onChange={(e) => setForm({ ...form, consent_scope: e.target.value })} aria-label="consent">
                          <option value="case_only">Consent: this case only</option>
                          <option value="reusable">Consent: reusable (publishable)</option>
                        </select>
                      </div>
                    </>
                  )}
                  <div style={{ marginTop: 10 }}><button className="primary" disabled={form.rationale.length < 10}>Submit decision</button></div>
                </form>
              )}
            </>
          )}
        </div>
      </div>
    </>
  );
}
