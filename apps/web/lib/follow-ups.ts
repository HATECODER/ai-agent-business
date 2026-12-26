/** Today's follow-ups. The list, its order and its reasons come from fixed rules in the API. */

export type FollowUpRule = "quote_expiring" | "quote_unanswered" | "open_handoff" | "follow_up_due" | "hot_lead_idle" | "reorder_due";

export interface NextAction {
  subject_key: string; lead_key: string | null; name: string; rule: FollowUpRule; priority: 1 | 2 | 3; reason: string;
  score: number | null; ticket_key: string | null; quote_key: string | null; interest: string; drafted_today: boolean;
}
export interface NextActionList { actions: NextAction[]; hidden: number; }

export const SUBJECT_KEY_PATTERN = /^[A-Za-z0-9_-]{3,120}$/;
export const PRIORITY_NAMES = { 1: "First", 2: "Today", 3: "When free" } as const;

/** The page that shows what this follow-up is about. */
export function followUpHref(action: Pick<NextAction, "ticket_key" | "quote_key" | "lead_key">): string | null {
  if (action.ticket_key) return `/inbox/${action.ticket_key}`;
  if (action.quote_key) return `/quotations/${action.quote_key}`;
  return action.lead_key ? `/leads/${action.lead_key}` : null;
}

/** The call for "Draft message" or "Not today", or null when the request is not one of ours. */
export function followUpCall(subject: string, action: string): { path: string; body: unknown } | null {
  if (!SUBJECT_KEY_PATTERN.test(subject)) return null;
  if (action === "draft") return { path: `/api/v1/next-actions/${subject}/draft`, body: undefined };
  return action === "dismiss" ? { path: `/api/v1/next-actions/${subject}/dismiss`, body: { reason: "" } } : null;
}
