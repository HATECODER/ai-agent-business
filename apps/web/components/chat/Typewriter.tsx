"use client";

import { useEffect, useState } from "react";

import { revealSlice } from "@/lib/richtext";
import { RichText } from "./RichText";

const FRAME_MS = 30;

/**
 * Reveals a fresh answer word by word (at most ~1.4 s whatever its length). Screen readers get the
 * whole answer once, from the visually hidden copy; the animated copy is hidden from them so the
 * live region does not announce every frame.
 */
export function Typewriter({ text, onDone }: { text: string; onDone?: () => void }) {
  const steps = Math.min(48, Math.max(8, Math.ceil(text.length / 12)));
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setStep(steps); return; }
    const timer = window.setInterval(() => setStep(value => {
      if (value + 1 >= steps) window.clearInterval(timer);
      return value + 1;
    }), FRAME_MS);
    return () => window.clearInterval(timer);
  }, [steps]);
  const done = step >= steps;
  useEffect(() => { if (done) onDone?.(); }, [done, onDone]);
  return <>
    <div className="sr-only"><RichText text={text} /></div>
    <div className={`rich-text${done ? "" : " typing"}`} aria-hidden="true"><RichText text={revealSlice(text, step, steps)} /></div>
  </>;
}
