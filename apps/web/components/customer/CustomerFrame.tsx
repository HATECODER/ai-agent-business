import { Briefcase, LogOut } from "lucide-react";
import type { ReactNode } from "react";

import { PublicFrame } from "@/components/ui/PublicFrame";
import { CUSTOMER_SIGN_IN, CUSTOMER_SIGN_UP } from "@/lib/customer-area";

/** The customer area's frame: who is signed in, sign out, and a way back to a business they work in. */
export function CustomerFrame({ email, hasWorkspace = false, children }: { email?: string; hasWorkspace?: boolean; children: ReactNode }) {
  return <PublicFrame>
    {email !== undefined && <nav className="customer-bar" aria-label="Customer account">
      <span className="customer-who">Customer account{email ? ` · ${email}` : ""}</span>
      <span className="customer-actions">
        {hasWorkspace && <a href="/start"><Briefcase size={15} aria-hidden="true" />Switch to business</a>}
        <a href="/auth/logout"><LogOut size={15} aria-hidden="true" />Sign out</a>
      </span>
    </nav>}
    {children}
  </PublicFrame>;
}

/** Signed out, not set up, or unreachable: the same calm message on every customer page. */
export function CustomerNotice({ state, returnTo = "/my" }: { state: "configuration" | "signed_out" | "unavailable"; returnTo?: string }) {
  if (state === "signed_out") {
    const back = encodeURIComponent(returnTo);
    const signIn = returnTo === "/my" ? CUSTOMER_SIGN_IN : `/auth/login?returnTo=${back}`;
    const signUp = returnTo === "/my" ? CUSTOMER_SIGN_UP : `/auth/login?screen_hint=signup&returnTo=${back}`;
    return <CustomerFrame><section className="panel pay-card">
      <span className="eyebrow">Customer account</span>
      <h1>Your orders and quotations in one place</h1>
      <p>Sign in to see what you bought from shops that use BizPilot, and to save links they send you.</p>
      <div className="start-actions">
        <a className="primary-button" href={signUp}>Create an account</a>
        <a className="secondary-button" href={signIn}>Sign in</a>
      </div>
    </section></CustomerFrame>;
  }
  return <CustomerFrame><section className="panel pay-card">
    <h1>{state === "configuration" ? "Customer accounts are not set up" : "Your account is unavailable"}</h1>
    <p>{state === "configuration" ? "This BizPilot site is not connected to its sign-in service yet." : "Try again in a minute."}</p>
  </section></CustomerFrame>;
}
