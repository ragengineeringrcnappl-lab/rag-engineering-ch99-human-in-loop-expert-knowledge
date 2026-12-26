import React, { useEffect, useState } from "react";

// Animated count-up for stat tiles. Non-numeric values are shown as they are.
export default function Counter({ value, duration = 700, suffix = "" }) {
  const numeric = typeof value === "number";
  const [shown, setShown] = useState(numeric ? 0 : value);
  useEffect(() => {
    if (!numeric) { setShown(value); return undefined; }
    const start = performance.now();
    let frame;
    const tick = (now) => {
      const t = Math.min(1, (now - start) / duration);
      setShown(Math.round(value * (1 - Math.pow(1 - t, 3)) * 100) / 100);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration, numeric]);
  return <span>{shown ?? "–"}{suffix}</span>;
}
