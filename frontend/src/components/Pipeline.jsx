import React, { useState } from "react";

// Stepper over the review lifecycle. Each stage explains what happens and which agent owns it.
const STAGES = [
  { name: "1. Ask", detail: "The requester asks. Identity and privacy agents check the caller and remove patient identifiers." },
  { name: "2. Retrieve", detail: "Retrieval agent embeds the question and searches active passages in pgvector." },
  { name: "3. Assess", detail: "Evidence agent checks confidence, coverage, conflicts and high-risk topics." },
  { name: "4. Route", detail: "Routing agent picks an eligible reviewer (role, expertise, conflicts, capacity). Answer is withheld." },
  { name: "5. Review", detail: "Reviewer accepts, amends, rejects or escalates. High-risk cases need a second independent reviewer." },
  { name: "6. Publish", detail: "Reusable corrections need two approvals, a passing evaluation gate, and then a new passage version." },
];

export default function Pipeline() {
  const [on, setOn] = useState(0);
  return (
    <div>
      <div className="stepper">
        {STAGES.map((s, i) => (
          <button key={s.name} className={`step ${on === i ? "on" : ""}`} onClick={() => setOn(i)}>{s.name}</button>
        ))}
      </div>
      <div className="card step-detail">{STAGES[on].detail}</div>
    </div>
  );
}
