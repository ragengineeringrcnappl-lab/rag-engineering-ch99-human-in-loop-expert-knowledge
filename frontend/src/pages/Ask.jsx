import React, { useState } from "react";
import { data } from "../api.js";
import Counter from "../components/Counter.jsx";
import Pipeline from "../components/Pipeline.jsx";
import Architecture from "../components/Architecture.jsx";

const SAMPLES = [
  { q: "What is the storage condition for Pulmora?", product: "Pulmora", escalate: false, note: "Supported: answered" },
  { q: "What is the maximum daily dose of Veloxa for adults?", product: "Veloxa", escalate: false, note: "Source conflict: routed" },
  { q: "Can Veloxa be used in pregnancy?", product: "Veloxa", escalate: false, note: "High-risk topic: routed" },
  { q: "Is Nerolin safe for an infant?", product: "Nerolin", escalate: false, note: "Pediatric: routed" },
];

export default function Ask({ session }) {
  const [question, setQuestion] = useState(SAMPLES[0].q);
  const [product, setProduct] = useState("Pulmora");
  const [escalate, setEscalate] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function ask(e) {
    e?.preventDefault();
    setBusy(true); setError("");
    const body = { question, escalate, top_k: 3 };
    if (product) body.product = product;
    const res = await data.ask(session?.access_token, body);
    setBusy(false);
    if (res.status === 401 || res.status === 403) { setError("Sign in as a requester to ask questions."); return; }
    if (res.status === 503) { setResult(res.data); setError("Review service unavailable. The answer was withheld (fail closed)."); return; }
    if (!res.ok && res.status !== 202) { setError(JSON.stringify(res.data?.detail || res.data)); return; }
    setResult(res.data);
  }

  return (
    <>
      <h1>Ask the knowledge base</h1>
      <p className="lead">Answers come only from approved passages. Low confidence, source conflicts, high-risk topics and
        escalations are withheld and routed to a qualified reviewer.</p>
      <div className="synthetic">SYNTHETIC DATA - NOT MEDICAL ADVICE. Every answer is labelled as synthetic.</div>

      <div className="grid2">
        <form className="card" onSubmit={ask}>
          <h2 style={{ marginTop: 0 }}>Question</h2>
          <textarea value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="question" />
          <div style={{ display: "flex", gap: 8, margin: "10px 0", flexWrap: "wrap" }}>
            <select value={product} onChange={(e) => setProduct(e.target.value)} aria-label="product">
              <option value="">Any product</option>
              <option>Veloxa</option><option>Nerolin</option><option>Pulmora</option>
            </select>
            <label><input type="checkbox" checked={escalate} onChange={(e) => setEscalate(e.target.checked)} /> Ask for expert review</label>
          </div>
          <button className="primary" disabled={busy || question.length < 3 || !session}>{busy ? "Checking…" : "Ask"}</button>
          <h2>Try a sample</h2>
          <div className="options">
            {SAMPLES.map((s) => (
              <button key={s.q} type="button" className="option" onClick={() => { setQuestion(s.q); setProduct(s.product); setEscalate(s.escalate); }}>
                {s.q} <span className="badge">{s.note}</span>
              </button>
            ))}
          </div>
        </form>

        <div className="card">
          <h2 style={{ marginTop: 0 }}>Result</h2>
          {error && <div className="msg err">{error}</div>}
          {!result && !error && <p className="lead">Ask a question to see the answer path or the review path.</p>}
          {result && (
            <>
              <div>
                <span className={`badge ${result.status === "answered" ? "ok" : "warn"}`}>{result.status}</span>
                <span className="badge">review: {result.review_status}</span>
                <span className="badge">confidence <Counter value={result.confidence} /></span>
              </div>
              <p><strong>{result.label}</strong></p>
              {result.answer && <div className="card">{result.answer}</div>}
              {result.case_id && (
                <p>Case <code>{result.case_id}</code> opened in queue <strong>{result.queue}</strong>. Answer withheld.</p>
              )}
              {result.triggers?.length > 0 && <p>Triggers: {result.triggers.map((t) => <span key={t} className="badge high">{t}</span>)}</p>}
              <p className="lead">{result.uncertainty_reason}</p>
              {result.evidence?.length > 0 && (
                <>
                  <h2>Evidence</h2>
                  {result.evidence.map((e) => (
                    <div key={`${e.passage_key}-${e.version}-${e.chunk_index}`} className="card" style={{ padding: 10 }}>
                      <code>{e.passage_key}</code> v{e.version} · {e.heading} · score {e.score.toFixed(2)}
                      <div className="lead" style={{ margin: "4px 0 0" }}>{e.content.slice(0, 180)}{e.content.length > 180 ? "…" : ""}</div>
                    </div>
                  ))}
                </>
              )}
              <p className="lead">Latency {result.latency_ms} ms · PII removed: {result.pii_redacted ? "yes" : "no"}</p>
            </>
          )}
        </div>
      </div>

      <h2>How the answer path works</h2>
      <div className="card"><Architecture /></div>
      <h2>Review lifecycle</h2>
      <Pipeline />
    </>
  );
}
