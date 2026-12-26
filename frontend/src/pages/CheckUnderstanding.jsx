import React, { useState } from "react";
import { TOPICS } from "../content/kb.js";
import Quiz from "../components/Quiz.jsx";

export default function CheckUnderstanding() {
  const [topic, setTopic] = useState(TOPICS[0].id);
  const current = TOPICS.find((t) => t.id === topic);
  return (
    <>
      <h1>Check My Understanding</h1>
      <p className="lead">Multiple-choice questions for each topic. Answers show immediately with an explanation.
        Each topic has at least seven questions.</p>
      <div className="topic-tabs">
        {TOPICS.map((t) => (
          <button key={t.id} className={topic === t.id ? "primary" : "ghost"} onClick={() => setTopic(t.id)}>{t.title}</button>
        ))}
      </div>
      <h2>{current.title} ({current.questions.length} questions)</h2>
      <Quiz key={current.id} questions={current.questions} />
    </>
  );
}
