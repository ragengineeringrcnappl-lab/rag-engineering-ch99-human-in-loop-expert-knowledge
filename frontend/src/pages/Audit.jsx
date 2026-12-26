import React, { useEffect, useState } from "react";
import { control } from "../api.js";

export default function Audit({ session }) {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!session) return;
    control.audit(session.access_token).then((r) => (r.ok ? setRows(r.data) : setErr(r.data?.detail?.message || "auditor role required")));
  }, [session]);

  if (!session) return <p>Sign in first.</p>;
  return (
    <>
      <h1>Audit trail</h1>
      <p className="lead">Append-only. Database triggers refuse UPDATE and DELETE on this table. Questions are stored as hashes; rationale text is not logged.</p>
      {err && <div className="msg err">{err}</div>}
      <div className="card" style={{ overflowX: "auto" }}>
        <table>
          <thead><tr><th>Time</th><th>Service</th><th>Action</th><th>Resource</th><th>Outcome</th><th>Actor</th><th>Reason</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{String(r.event_time).replace("T", " ").slice(0, 19)}</td><td>{r.service}</td><td>{r.action}</td>
                <td><code>{r.resource}</code></td>
                <td><span className={`badge ${r.outcome === "success" || r.outcome === "allowed" ? "ok" : r.outcome === "denied" ? "high" : "warn"}`}>{r.outcome}</span></td>
                <td>{r.actor_id || "–"}</td><td>{r.reason_code || "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
