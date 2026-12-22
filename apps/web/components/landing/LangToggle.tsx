"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { LANG_COOKIE, preferenceCookie, type LangChoice } from "@/lib/ui-prefs";

/** EN / বাংলা switch for the landing page. The server reads the cookie, so the page renders in one language. */
export function LangToggle({ lang, label }: { lang: LangChoice; label: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  function choose(next: LangChoice) {
    if (next === lang) return;
    document.cookie = preferenceCookie(LANG_COOKIE, next, window.location.protocol === "https:");
    startTransition(() => router.refresh());
  }
  return <div className="segmented lang-toggle" role="group" aria-label={label} aria-busy={pending}>
    <button type="button" lang="en" aria-pressed={lang === "en"} onClick={() => choose("en")}>EN</button>
    <button type="button" lang="bn" aria-pressed={lang === "bn"} onClick={() => choose("bn")}>বাংলা</button>
  </div>;
}
