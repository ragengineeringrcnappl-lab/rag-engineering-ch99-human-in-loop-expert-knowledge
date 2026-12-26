import React, { useEffect, useState } from "react";
import { control, data } from "../api.js";

export default function Publications({ session, can }) {
  const token = session?.access_token;
  const [changes, setChanges] = useState([]);
  const [passages, setPassages] = useState([]);
  const [selected, setSelected] = useState(null);
  const [msg, setMsg] = useState(null);
  const [rationale, setRationale] = useState("");
  const [reason, setReason] = useState("");

  async function refresh() {
    if (!token) return;
    const [c, p] = await Promise.all([control.changes(token), data.passages()]);
    setChanges(c.ok ? c.data : []);
    setPassages(p.ok ? p.data : []);
  }
  useEffect(() => { refresh(); }, [token]);

  if (!session) return <p>Sign in first.</p>;
  const current = changes.find((c) => c.change_id === selected);

  async function act(label, fn) {
    const res = await fn();
    if (res.ok) setMsg({ ok: true, text: `${label}: ${res.data.status || "done"}${res.data.evaluation_ref ? ` (${res.data.evaluation_ref})` : ""}` });
    else setMsg({ ok: false, text: res.data?.detail?.message || res.data?.detail || `${label} refused` });
    refresh();
  }

  const approverRole = can("source_owner") ? "source_owner" : can("compliance_approver") ? "compliance_approver" : null;

  return (
    <>
      <h1>Publications and knowledge versions</h1>
      <p className="lead">A reviewed correction becomes a new passage version only after dual approval (source owner and compliance),
        a passing evaluation gate and an explicit publish step. Rollback restores the previous version and re-indexes it.
        The proposer and the reviewers of the case cannot approve their own change.</p>

      <div className="grid2">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Proposed changes</h2>
          <table>
            <thead><tr><th>Change</th><th>Passage</th><th>Status</th></tr></thead>
            <tbody>
              {changes.map((c) => (
                <tr key={c.change_id} className={`row ${selected === c.change_id ? "sel" : ""}`} onClick={() => { setSelected(c.change_id); setMsg(null); }}>
                  <td><code>{c.change_id}</code></td>
                  <td>{c.passage_key} v{c.source_version}→v{c.new_version}</td>
                  <td>{c.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {changes.length === 0 && <p className="lead">No changes yet. Amend a case with reusable consent to propose one.</p>}
        </div>

        <div className="card">
          {!current && <p className="lead">Select a change.</p>}
          {current && (
            <>
              <h2 style={{ marginTop: 0 }}><code>{current.change_id}</code> · <span className="badge">{current.status}</span></h2>
              <p>Index version {current.index_version ?? "–"} · evaluation {current.evaluation_ref || "not run"} · rollback {current.rollback_ref || "–"}</p>
              <h2>Proposed content</h2>
              <div className="card">{current.new_content}</div>
              <h2>Approvals</h2>
              {current.approvals.length === 0 ? <p className="lead">None yet.</p> : (
                <ul>{current.approvals.map((a, i) => <li key={i}>{a.approver_role} · {a.approver_id}: {a.decision}</li>)}</ul>
              )}
              {msg && <div className={`msg ${msg.ok ? "ok" : "err"}`}>{msg.text}</div>}

              {approverRole && current.status === "pending_approval" && (
                <>
                  <textarea placeholder="Approval rationale" value={rationale} onChange={(e) => setRationale(e.target.value)} aria-label="approval rationale" />
                  <div style={{ marginTop: 8 }}>
                    <button className="primary" onClick={() => act("Approve", () => control.approve(token, current.change_id, { approver_role: approverRole, decision: "approve", rationale }))}>Approve as {approverRole}</button>{" "}
                    <button className="ghost" onClick={() => act("Reject", () => control.approve(token, current.change_id, { approver_role: approverRole, decision: "reject", rationale }))}>Reject</button>
                  </div>
                </>
              )}
              {can("platform_admin") && current.status === "approved" && (
                <button className="primary" style={{ marginTop: 10 }} onClick={() => act("Publish", () => control.publish(token, current.change_id))}>Publish new version</button>
              )}
              {can("compliance_approver", "platform_admin") && current.status === "published" && (
                <>
                  <textarea style={{ marginTop: 10 }} placeholder="Rollback reason (at least 10 characters)" value={reason} onChange={(e) => setReason(e.target.value)} aria-label="rollback reason" />
                  <button className="ghost" disabled={reason.length < 10} onClick={() => act("Rollback", () => control.rollback(token, current.change_id, { reason }))}>Roll back to previous version</button>
                </>
              )}
            </>
          )}
        </div>
      </div>

      <h2>Active passages (what the answer path can cite)</h2>
      <div className="card" style={{ overflowX: "auto" }}>
        <table>
          <thead><tr><th>Passage</th><th>Version</th><th>Product</th><th>Origin</th><th>Claim value</th><th>Index</th></tr></thead>
          <tbody>
            {passages.map((p) => (
              <tr key={`${p.passage_key}-${p.version}-${p.chunk_index}`}>
                <td><code>{p.passage_key}</code></td><td>v{p.version}</td><td>{p.product}</td>
                <td>{p.origin === "expert_correction" ? <span className="badge ok">expert correction</span> : <span className="badge">label</span>}</td>
                <td>{p.claim_value}</td><td>{p.index_version}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
