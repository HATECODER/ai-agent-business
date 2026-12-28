import { AlertTriangle, CheckCircle2, Info, Lock, XCircle } from "lucide-react";
import type { ReactNode } from "react";

type Tone = "warning" | "info" | "error" | "success";
const ICONS = { warning: AlertTriangle, info: Info, error: XCircle, success: CheckCircle2 } as const;

/** A titled callout with an icon. Errors are announced as alerts. */
export function Notice({ tone, title, children, role }: { tone: Tone; title: string; children?: ReactNode; role?: "status" | "alert" }) {
  const Icon = ICONS[tone];
  return <section className={`notice ${tone}`} role={role ?? (tone === "error" ? "alert" : undefined)}>
    <Icon className="notice-icon" size={18} aria-hidden="true" />
    <div className="notice-text"><strong>{title}</strong>{children && <span>{children}</span>}</div>
  </section>;
}

type LoadState = "configuration" | "signed_out" | "denied" | "unavailable" | "not_found" | "ready";

/**
 * The shared signed-out / access-denied / service-down message for a page.
 * `subject` is lower case ("drafts"); `title` names the page ("Drafts").
 */
export function StateNotice({ state, subject, title, denied }: { state: LoadState; subject: string; title: string; denied: string }) {
  if (state === "ready") return null;
  if (state === "signed_out") {
    return <section className="notice warning state-notice">
      <Lock className="notice-icon" size={18} aria-hidden="true" />
      <div className="notice-text"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see {subject}.</span></div>
    </section>;
  }
  if (state === "denied") {
    return <Notice tone="warning" title="Not available for your role">{denied} Ask the owner if you need it, or <a href="/start">switch workspace</a>.</Notice>;
  }
  return <Notice tone="error" title={`${title} unavailable`}>The BizPilot service could not be reached. Try again in a minute.</Notice>;
}
