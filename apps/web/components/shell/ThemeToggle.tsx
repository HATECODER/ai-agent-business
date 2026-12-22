"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

import { THEME_COOKIE, nextTheme, parseTheme, preferenceCookie, type ThemeChoice } from "@/lib/ui-prefs";

const LABELS: Record<ThemeChoice, string> = { system: "System theme", light: "Light theme", dark: "Dark theme" };
const ICONS = { system: Monitor, light: Sun, dark: Moon } as const;

/** Cycles system → light → dark. The server reads the cookie, so reloads never flash. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<ThemeChoice>("system");

  useEffect(() => { setTheme(parseTheme(document.documentElement.dataset.theme)); }, []);

  function change() {
    const next = nextTheme(theme);
    setTheme(next);
    const root = document.documentElement;
    if (next === "system") delete root.dataset.theme; else root.dataset.theme = next;
    document.cookie = preferenceCookie(THEME_COOKIE, next, window.location.protocol === "https:");
  }

  const Icon = ICONS[theme];
  return <button type="button" className="icon-button" onClick={change}
    aria-label={`${LABELS[theme]}. Switch to ${LABELS[nextTheme(theme)].toLowerCase()}`} title={LABELS[theme]}>
    <Icon size={18} aria-hidden="true" />
  </button>;
}
