"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

import { THEME_COOKIE, nextTheme, parseTheme, preferenceCookie, type ThemeChoice } from "@/lib/ui-prefs";

const LABELS: Record<ThemeChoice, string> = { system: "System theme", light: "Light theme", dark: "Dark theme" };
const ICONS = { system: Monitor, light: Sun, dark: Moon } as const;

const THEME_EVENT = "bizpilot:theme";

/** Applies and remembers a theme; other toggles on the page follow along. */
export function applyTheme(next: ThemeChoice) {
  const root = document.documentElement;
  if (next === "system") delete root.dataset.theme; else root.dataset.theme = next;
  document.cookie = preferenceCookie(THEME_COOKIE, next, window.location.protocol === "https:");
  window.dispatchEvent(new CustomEvent(THEME_EVENT));
}

/** Cycles system → light → dark. The server reads the cookie, so reloads never flash. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<ThemeChoice>("system");

  useEffect(() => {
    const sync = () => setTheme(parseTheme(document.documentElement.dataset.theme));
    sync();
    window.addEventListener(THEME_EVENT, sync);
    return () => window.removeEventListener(THEME_EVENT, sync);
  }, []);

  function change() { applyTheme(nextTheme(theme)); }

  const Icon = ICONS[theme];
  return <button type="button" className="icon-button" onClick={change}
    aria-label={`${LABELS[theme]}. Switch to ${LABELS[nextTheme(theme)].toLowerCase()}`} title={LABELS[theme]}>
    <Icon size={18} aria-hidden="true" />
  </button>;
}
