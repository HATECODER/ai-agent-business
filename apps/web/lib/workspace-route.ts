/**
 * Which pages belong to a business workspace, and where to send a signed-in login that has not
 * chosen one yet. Pure, so it is unit-tested; proxy.ts and the start page use it.
 */

/** Pages that read or change one business's data. Everything else is public or per login. */
export const MERCHANT_PAGES = [
  "/dashboard", "/copilot", "/agents", "/inventory", "/invoices", "/approvals", "/drafts", "/profile",
  "/workflows", "/purchases", "/appointments", "/members", "/audit", "/leads", "/quotations", "/inbox",
  "/customers", "/settings",
] as const;

const HOME = "/dashboard";
const BASE = "https://bizpilot.invalid";

export function isMerchantPage(pathname: string): boolean {
  return MERCHANT_PAGES.some(page => pathname === page || pathname.startsWith(`${page}/`));
}

/** Where to go after choosing a workspace: a merchant page on this site, else the dashboard. */
export function safeNext(value: unknown): string {
  if (typeof value !== "string" || value.length === 0 || value.length > 300 || !value.startsWith("/") || value.startsWith("//")) return HOME;
  try {
    const url = new URL(value, BASE);
    if (url.origin !== BASE || !isMerchantPage(url.pathname)) return HOME;
    return `${url.pathname}${url.search}`;
  } catch {
    return HOME;
  }
}

/** The start page, remembering the page the login asked for. */
export function startPath(pathname: string, search = ""): string {
  const next = safeNext(`${pathname}${search}`);
  return next === HOME ? "/start" : `/start?next=${encodeURIComponent(next)}`;
}

/** A session that has not picked a workspace must pick one before any business page. */
export function needsWorkspaceChoice(pathname: string, session: object | null | undefined): boolean {
  return Boolean(session) && !(session as { bizpilotWorkspace?: unknown }).bizpilotWorkspace && isMerchantPage(pathname);
}
