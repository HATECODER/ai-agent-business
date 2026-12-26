"use client";

import { useEffect, useState } from "react";

import { PROPOSAL_DECIDED } from "../ProposalCard";

export const INBOX_CHANGED = "bizpilot:inbox-changed";

const FRESH_MS = 30_000;
/** Each sidebar badge: where its number comes from and the event that changes it. */
const SOURCES = {
  approvals: { path: "/api/bff/proposals", event: PROPOSAL_DECIDED, read: (body: { proposals?: unknown }) => Array.isArray(body.proposals) ? body.proposals.length : null },
  inbox: { path: "/api/bff/inbox", event: INBOX_CHANGED, read: (body: { open_count?: unknown }) => typeof body.open_count === "number" ? body.open_count : null },
};
export type Badge = keyof typeof SOURCES;

// Survives client-side navigation (each page mounts its own shell) without refetching on every click.
const cache: Partial<Record<Badge, { count: number; at: number }>> = {};

async function fetchCount(badge: Badge): Promise<number | null> {
  try {
    const response = await fetch(SOURCES[badge].path, { credentials: "same-origin" });
    return response.ok ? SOURCES[badge].read(await response.json()) : null;
  } catch { return null; }
}

/** How many items wait for a person, for a sidebar badge. Null until known or when hidden. */
export function usePendingCount(badge: Badge, enabled: boolean): number | null {
  const [count, setCount] = useState<number | null>(cache[badge]?.count ?? null);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    const refresh = async (force: boolean) => {
      const known = cache[badge];
      if (!force && known && Date.now() - known.at < FRESH_MS) { setCount(known.count); return; }
      const value = await fetchCount(badge);
      if (value === null || !alive) return;
      cache[badge] = { count: value, at: Date.now() };
      setCount(value);
    };
    void refresh(false);
    const { event } = SOURCES[badge];
    const onChanged = () => void refresh(true);
    const onFocus = () => void refresh(false);
    window.addEventListener(event, onChanged);
    window.addEventListener("focus", onFocus);
    return () => { alive = false; window.removeEventListener(event, onChanged); window.removeEventListener("focus", onFocus); };
  }, [badge, enabled]);
  return enabled ? count : null;
}
