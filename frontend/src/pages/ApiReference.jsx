import React, { useEffect, useState } from "react";
import { control, data } from "../api.js";

// Lists every operation of both services from their OpenAPI documents. Full interactive docs are on Swagger UI.
function operations(spec) {
  const out = [];
  for (const [path, methods] of Object.entries(spec?.paths || {})) {
    for (const [method, op] of Object.entries(methods)) {
      out.push({ method: method.toUpperCase(), path, summary: op.summary || op.operationId || "" });
    }
  }
  return out;
}

function Table({ rows }) {
  return (
    <table>
      <thead><tr><th>Method</th><th>Path</th><th>Summary</th></tr></thead>
      <tbody>
        {rows.map((r) => (
          <tr key={`${r.method}-${r.path}`}><td><span className="badge">{r.method}</span></td><td><code>{r.path}</code></td><td>{r.summary}</td></tr>
        ))}
      </tbody>
    </table>
  );
}

export default function ApiReference() {
  const [control_, setControl] = useState(null);
  const [data_, setData] = useState(null);
  useEffect(() => {
    control.openapi().then((r) => setControl(r.ok ? operations(r.data) : []));
    data.openapi().then((r) => setData(r.ok ? operations(r.data) : []));
  }, []);
  return (
    <>
      <h1>API reference</h1>
      <p className="lead">Two FastAPI services. The control plane owns review, approvals and publication. The data plane answers questions.
        Both publish OpenAPI with Swagger UI and ReDoc.</p>
      <div className="grid2">
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Control plane (port 8116)</h2>
          <p><a href="http://localhost:8116/docs" target="_blank" rel="noreferrer">Swagger UI</a> · <a href="http://localhost:8116/redoc" target="_blank" rel="noreferrer">ReDoc</a> · <a href="http://localhost:8116/openapi.json" target="_blank" rel="noreferrer">openapi.json</a></p>
          {control_ ? <Table rows={control_} /> : <p className="lead">Loading…</p>}
        </div>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Data plane (port 8117)</h2>
          <p><a href="http://localhost:8117/docs" target="_blank" rel="noreferrer">Swagger UI</a> · <a href="http://localhost:8117/redoc" target="_blank" rel="noreferrer">ReDoc</a> · <a href="http://localhost:8117/openapi.json" target="_blank" rel="noreferrer">openapi.json</a></p>
          {data_ ? <Table rows={data_} /> : <p className="lead">Loading…</p>}
        </div>
      </div>
    </>
  );
}
