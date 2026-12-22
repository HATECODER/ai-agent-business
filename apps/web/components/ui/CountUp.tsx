"use client";

import { useEffect, useState } from "react";

/**
 * A number that counts up once when it first appears. The server renders the final value,
 * so the figure is correct without JavaScript and for people who prefer reduced motion.
 */
export function CountUp({ value, prefix = "", duration = 700 }: { value: number; prefix?: string; duration?: number }) {
  const [shown, setShown] = useState(value);

  useEffect(() => {
    if (value === 0 || window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(value); return; }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      setShown(Math.round(value * (1 - Math.pow(1 - t, 3))));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    setShown(0);
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration]);

  return <><span className="sr-only">{prefix}{value.toLocaleString("en-US")}</span><span aria-hidden="true">{prefix}{shown.toLocaleString("en-US")}</span></>;
}
