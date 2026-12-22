"use client";

import { useEffect, useState } from "react";

import { PROPOSAL_DECIDED } from "../ProposalCard";

const FRESH_MS = 30_000;
// Survives client-side navigation (each page mounts its own shell) without refetching on every click.
let cache: { count: number; at: number } | null = null;

async function fetchCount(): Promise<number | null> {
  try {
    const response = await fetch("/api/bff/proposals", { credentials: "same-origin" });
    if (!response.ok) return null;
    const body = await response.json() as { proposals?: unknown[] };
    return Array.isArray(body.proposals) ? body.proposals.length : null;
  } catch { return null; }
}

/** Number of proposals waiting for approval, for the sidebar badge. Null until known or when hidden. */
export function usePendingCount(enabled: boolean): number | null {
  const [count, setCount] = useState<number | null>(cache?.count ?? null);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    const refresh = async (force: boolean) => {
      if (!force && cache && Date.now() - cache.at < FRESH_MS) { setCount(cache.count); return; }
      const value = await fetchCount();
      if (value === null || !alive) return;
      cache = { count: value, at: Date.now() };
      setCount(value);
    };
    void refresh(false);
    const onDecided = () => void refresh(true);
    const onFocus = () => void refresh(false);
    window.addEventListener(PROPOSAL_DECIDED, onDecided);
    window.addEventListener("focus", onFocus);
    return () => { alive = false; window.removeEventListener(PROPOSAL_DECIDED, onDecided); window.removeEventListener("focus", onFocus); };
  }, [enabled]);
  return enabled ? count : null;
}
