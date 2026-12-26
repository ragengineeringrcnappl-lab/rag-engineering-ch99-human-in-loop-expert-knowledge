import React, { useState } from "react";

// Multiple-choice quiz with immediate feedback and a score summary.
export default function Quiz({ questions }) {
  const [answers, setAnswers] = useState({});
  const answered = Object.keys(answers).length;
  const correct = questions.filter((q, i) => answers[i] === q.answer).length;
  const done = answered === questions.length;

  return (
    <div className="quiz">
      <div className="quiz-progress"><div className="quiz-bar" style={{ width: `${(answered / questions.length) * 100}%` }} /></div>
      {questions.map((q, i) => {
        const chosen = answers[i];
        return (
          <div key={i} className="card quiz-card" style={{ animationDelay: `${i * 60}ms` }}>
            <div className="quiz-q"><span className="qnum">{i + 1}</span>{q.question}</div>
            <div className="options">
              {q.options.map((opt, j) => {
                const cls = chosen === undefined ? "" : j === q.answer ? "right" : j === chosen ? "wrong" : "";
                return (
                  <button key={j} className={`option ${cls}`} disabled={chosen !== undefined}
                    onClick={() => setAnswers({ ...answers, [i]: j })}>{opt}</button>
                );
              })}
            </div>
            {chosen !== undefined && <div className={`explain ${chosen === q.answer ? "ok" : "no"}`}>{q.explain}</div>}
          </div>
        );
      })}
      {done && (
        <div className="card score">
          You scored {correct} of {questions.length}.{" "}
          {correct === questions.length ? "Full marks. Move on to the next topic." : "Re-read the matching section and try again."}
        </div>
      )}
    </div>
  );
}
