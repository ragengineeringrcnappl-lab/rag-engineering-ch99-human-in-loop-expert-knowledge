import React from "react";

// Animated architecture diagram. Dashed flows show the answer path and the review path.
export default function Architecture() {
  const box = (x, y, title, sub, color) => (
    <g className="node" transform={`translate(${x},${y})`}>
      <rect width="180" height="66" rx="12" fill="#fff" stroke={color} strokeWidth="2" />
      <text x="90" y="28" textAnchor="middle" fontSize="14" fontWeight="700" fill="#1d2433">{title}</text>
      <text x="90" y="48" textAnchor="middle" fontSize="11" fill="#5d6676">{sub}</text>
    </g>
  );
  return (
    <svg className="arch" viewBox="0 0 860 300" role="img" aria-label="Architecture diagram">
      <defs>
        <marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 z" fill="#0f766e" />
        </marker>
      </defs>
      {box(10, 30, "Requester UI", "nginx :8208", "#0f766e")}
      {box(230, 30, "Data plane", "answer graph :8117", "#0f766e")}
      {box(450, 30, "Control plane", "review graph :8116", "#b45309")}
      {box(670, 30, "PostgreSQL", "pgvector :5448", "#1d4ed8")}
      {box(230, 190, "Evidence agents", "retrieve · assess · route", "#0f766e")}
      {box(450, 190, "Review agents", "route · plan · publish", "#b45309")}
      {box(670, 190, "Audit (append-only)", "triggers block UPDATE", "#1d4ed8")}
      <line className="flow" x1="190" y1="63" x2="226" y2="63" stroke="#0f766e" strokeWidth="2" markerEnd="url(#arrow)" />
      <line className="flow" x1="410" y1="63" x2="446" y2="63" stroke="#b45309" strokeWidth="2" markerEnd="url(#arrow)" />
      <line className="flow" x1="630" y1="63" x2="666" y2="63" stroke="#1d4ed8" strokeWidth="2" markerEnd="url(#arrow)" />
      <line className="flow" x1="320" y1="96" x2="320" y2="186" stroke="#0f766e" strokeWidth="2" markerEnd="url(#arrow)" />
      <line className="flow" x1="540" y1="96" x2="540" y2="186" stroke="#b45309" strokeWidth="2" markerEnd="url(#arrow)" />
      <line className="flow" x1="630" y1="223" x2="666" y2="223" stroke="#1d4ed8" strokeWidth="2" markerEnd="url(#arrow)" />
      <text x="20" y="150" fontSize="12" fill="#5d6676">Answer path: confident and supported → answer</text>
      <text x="20" y="168" fontSize="12" fill="#5d6676">Review path: any trigger → withheld, case routed</text>
    </svg>
  );
}
