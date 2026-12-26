import React from "react";
import { ABOUT, GLOSSARY, TOOLS, CODE } from "../content/kb.js";
import Architecture from "../components/Architecture.jsx";

export default function KnowledgeBase({ section, onNavigate }) {
  if (section === "kb-about") {
    return (
      <div className="kb-body">
        <h1>{ABOUT.title}</h1>
        <p className="lead">{ABOUT.intro}</p>
        <div className="synthetic">SYNTHETIC DATA - NOT MEDICAL ADVICE</div>
        <div className="card"><Architecture /></div>
        <div className="card"><ul>{ABOUT.points.map((p) => <li key={p}>{p}</li>)}</ul></div>
        <p>Next: <button className="ghost" onClick={() => onNavigate("kb-glossary")}>Term Glossary</button></p>
      </div>
    );
  }
  if (section === "kb-glossary") {
    return (
      <div className="kb-body">
        <h1>Term Glossary</h1>
        <p className="lead">Plain definitions of the terms used in the UI, the code and the evaluation.</p>
        <div className="card"><dl>{GLOSSARY.map(([term, def]) => <React.Fragment key={term}><dt>{term}</dt><dd>{def}</dd></React.Fragment>)}</dl></div>
      </div>
    );
  }
  if (section === "kb-tools") {
    return (
      <div className="kb-body">
        <h1>Tools &amp; Frameworks</h1>
        <p className="lead">What each part is for, and why it was chosen.</p>
        <div className="stack-list">
          {TOOLS.map(([name, role]) => <div key={name} className="card"><strong>{name}</strong><p className="lead" style={{ margin: "6px 0 0" }}>{role}</p></div>)}
        </div>
      </div>
    );
  }
  return (
    <div className="kb-body">
      <h1>Explain the Code</h1>
      <p className="lead">Where to look in the repository, and what each part does. Start with the review path in review_graph.py.</p>
      <div className="card"><table><thead><tr><th>Path</th><th>What it does</th></tr></thead>
        <tbody>{CODE.map(([p, d]) => <tr key={p}><td><code>{p}</code></td><td>{d}</td></tr>)}</tbody></table></div>
      <h2>Walkthrough</h2>
      <div className="card">
        <ol>
          <li>A requester calls <code>POST /v1/ask</code> on the data plane. The identity agent verifies the signed token.</li>
          <li>The privacy agent removes patient identifiers. The retrieval agent embeds the question and searches pgvector.</li>
          <li>The evidence agent checks confidence, coverage, conflicts and risk. Any trigger withholds the answer.</li>
          <li>The data plane posts the redacted case to the control plane. The routing agent picks an eligible reviewer.</li>
          <li>The reviewer's decision runs through the review graph in one transaction, with an optimistic version check.</li>
          <li>A reusable correction becomes a change. Two approvals and a passing evaluation gate are required before publication.</li>
          <li>Publication writes a new passage version and re-indexes. Rollback restores the previous version.</li>
        </ol>
      </div>
    </div>
  );
}
