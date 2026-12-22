/** Display preferences kept in plain cookies so the server renders the right theme with no flash. */

export type ThemeChoice = "system" | "light" | "dark";
export type SidebarChoice = "expanded" | "collapsed";

export const THEME_COOKIE = "bp_theme";
export const SIDEBAR_COOKIE = "bp_sidebar";

const ONE_YEAR = 60 * 60 * 24 * 365;

export function parseTheme(value: string | undefined): ThemeChoice {
  return value === "light" || value === "dark" ? value : "system";
}

export function parseSidebar(value: string | undefined): SidebarChoice {
  return value === "collapsed" ? "collapsed" : "expanded";
}

/** The order the theme button cycles through. */
export function nextTheme(current: ThemeChoice): ThemeChoice {
  return current === "system" ? "light" : current === "light" ? "dark" : "system";
}

/** A cookie string with no identity data: readable by the page, sent only to this site. */
export function preferenceCookie(name: string, value: string, secure: boolean): string {
  return `${name}=${value}; Path=/; Max-Age=${ONE_YEAR}; SameSite=Lax${secure ? "; Secure" : ""}`;
}

export type Account = "signed_in" | "signed_out" | "unknown";

/** Which account control the top bar shows for a page's load state. */
export function accountFor(state: string): Account {
  if (state === "signed_out") return "signed_out";
  if (state === "ready" || state === "denied" || state === "not_found") return "signed_in";
  return "unknown";
}

export const LANG_COOKIE = "bp_lang";
export type LangChoice = "en" | "bn";

/** Landing-page language; anything unknown falls back to English. */
export function parseLang(value: string | undefined | null): LangChoice {
  return value === "bn" ? "bn" : "en";
}
