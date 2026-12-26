import React, { useEffect, useState } from "react";
import { control } from "../api.js";
import Counter from "../components/Counter.jsx";

export default function Metrics({ session }) {
  const [m, setM] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!session) return;
    control.metrics(session.access_token).then((r) => (r.ok ? setM(r.data) : setErr(r.data?.detail?.message || "metrics need the auditor or platform admin role")));
  }, [session]);

  if (!session) return <p>Sign in first.</p>;
  if (err) return <div className="msg err">{err}</div>;
  if (!m) return <p className="lead">Loading…</p>;
  const maxQueue = Math.max(1, ...m.queues.map((q) => q.total));

  return (
    <>
      <h1>Review metrics</h1>
      <p className="lead">Computed from the review tables. Small synthetic sample: treat these as a demonstration, not a benchmark.</p>
      <div className="grid4">
        <div className="card"><div className="stat"><Counter value={m.total} /></div><div className="stat-label">Cases opened</div></div>
        <div className="card"><div className="stat"><Counter value={m.acceptance_rate * 100} suffix="%" /></div><div className="stat-label">Acceptance rate (accepted / decided)</div></div>
        <div className="card"><div className="stat"><Counter value={m.time_to_first_review_s} suffix=" s" /></div><div className="stat-label">Mean time to first review</div></div>
        <div className="card"><div className="stat"><Counter value={m.inter_reviewer_agreement == null ? "n/a" : m.inter_reviewer_agreement * 100} suffix={m.inter_reviewer_agreement == null ? "" : "%"} /></div><div className="stat-label">Agreement on two-review cases ({m.two_review_cases})</div></div>
        <div className="card"><div className="stat"><Counter value={m.duplicates} /></div><div className="stat-label">Recurring questions linked</div></div>
        <div className="card"><div className="stat"><Counter value={m.pii_cases} /></div><div className="stat-label">Cases with PII removed</div></div>
        <div className="card"><div className="stat"><Counter value={m.high_risk_cases} /></div><div className="stat-label">High-risk cases</div></div>
        <div className="card"><div className="stat"><Counter value={m.adjudications} /></div><div className="stat-label">Adjudications</div></div>
      </div>
      <div className="grid2">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Queue depth</h2>
          <div className="bars">
            {m.queues.map((q) => (
              <div className="bar-row" key={q.queue}>
                <span>{q.queue}</span>
                <div className="bar-track"><div className="bar-fill" style={{ width: `${(q.total / maxQueue) * 100}%` }} /></div>
                <span>{q.open_cases} open / {q.total}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Changes by status</h2>
          <table><tbody>{Object.entries(m.changes_by_status).map(([status, n]) => <tr key={status}><td>{status}</td><td>{n}</td></tr>)}</tbody></table>
          {Object.keys(m.changes_by_status).length === 0 && <p className="lead">No changes yet.</p>}
        </div>
      </div>
    </>
  );
}
