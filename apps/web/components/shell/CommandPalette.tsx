"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { ArrowRight, CornerDownLeft, LogIn, LogOut, Monitor, Moon, Search, Sparkles, Sun, ArrowLeftRight, type LucideIcon } from "lucide-react";

import { GO_KEYS, isTypingTarget, rankCommands, type Command } from "@/lib/commands";
import type { Account } from "@/lib/ui-prefs";
import { NAV_GROUPS } from "./nav";
import { applyTheme } from "./ThemeToggle";

interface PaletteCommand extends Command { icon: LucideIcon; run: () => void; }

const KEYWORDS: Record<string, string> = {
  dashboard: "home today overview", copilot: "ask ai chat question", approvals: "approve reject pending proposals",
  agents: "ai team bots", drafts: "posts captions content", workflows: "automation rules", inventory: "stock products sku",
  invoices: "payments due money baki taka", purchases: "supplier order restock", appointments: "booking calendar schedule",
  profile: "business settings shop", members: "staff team invite roles",
};
const GO_HINT: Record<string, string> = Object.fromEntries(Object.entries(GO_KEYS).map(([key, path]) => [path, `G ${key.toUpperCase()}`]));

/** Ctrl/⌘+K: jump to any page or run an action. Also handles the "g then letter" shortcuts. */
export function CommandPalette({ account, open, setOpen }: { account: Account; open: boolean; setOpen: (value: boolean) => void }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);

  const commands = useMemo<PaletteCommand[]>(() => {
    const go = (href: string) => () => router.push(href);
    const hard = (href: string) => () => window.location.assign(href);
    const pages: PaletteCommand[] = NAV_GROUPS.flatMap(group => group.items).map(item => ({
      id: item.id, label: item.label, group: "Go to", keywords: KEYWORDS[item.id], icon: item.icon, hint: GO_HINT[item.href], run: go(item.href),
    }));
    const actions: PaletteCommand[] = [
      { id: "theme-light", label: "Light theme", group: "Appearance", keywords: "mode colour", icon: Sun, run: () => applyTheme("light") },
      { id: "theme-dark", label: "Dark theme", group: "Appearance", keywords: "mode night colour", icon: Moon, run: () => applyTheme("dark") },
      { id: "theme-system", label: "System theme", group: "Appearance", keywords: "mode auto colour", icon: Monitor, run: () => applyTheme("system") },
      ...(account === "signed_in" ? [
        { id: "switch", label: "Switch workspace", group: "Account", keywords: "business shop change", icon: ArrowLeftRight, run: hard("/start") },
        { id: "logout", label: "Sign out", group: "Account", keywords: "log out exit", icon: LogOut, run: hard("/auth/logout") },
      ] : [
        { id: "login", label: "Sign in", group: "Account", keywords: "log in", icon: LogIn, run: hard("/auth/login") },
      ]),
    ];
    return [...pages, ...actions];
  }, [account, router]);

  const results = useMemo(() => {
    const ranked = rankCommands(query, commands);
    const text = query.trim();
    if (account !== "signed_in" || text.length < 2) return ranked;
    const ask: PaletteCommand = { id: "ask", label: `Ask BizPilot: “${text.slice(0, 80)}”`, group: "Assistant", icon: Sparkles, run: () => router.push(`/copilot?q=${encodeURIComponent(text.slice(0, 500))}`) };
    return [...ranked, ask];
  }, [query, commands, account, router]);

  useEffect(() => { setIndex(0); }, [query]);

  useEffect(() => {
    if (open) {
      returnTo.current = document.activeElement as HTMLElement | null;
      setQuery("");
      window.setTimeout(() => inputRef.current?.focus(), 20);
    } else {
      returnTo.current?.focus?.();
    }
  }, [open]);

  // Global shortcuts.
  useEffect(() => {
    let pendingG = 0;
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setOpen(!open); return; }
      if (open || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (isTypingTarget(target?.tagName, Boolean(target?.isContentEditable))) return;
      const key = event.key.toLowerCase();
      if (pendingG && Date.now() - pendingG < 1200 && GO_KEYS[key]) { event.preventDefault(); pendingG = 0; router.push(GO_KEYS[key]); return; }
      pendingG = key === "g" ? Date.now() : 0;
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, setOpen, router]);

  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${index}"]`)?.scrollIntoView({ block: "nearest" });
  }, [index]);

  function choose(command: PaletteCommand | undefined) {
    if (!command) return;
    setOpen(false);
    command.run();
  }

  function onKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") { event.preventDefault(); setOpen(false); }
    else if (event.key === "ArrowDown") { event.preventDefault(); setIndex(value => Math.min(value + 1, results.length - 1)); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setIndex(value => Math.max(value - 1, 0)); }
    else if (event.key === "Enter") { event.preventDefault(); choose(results[index]); }
    else if (event.key === "Tab") { event.preventDefault(); }
  }

  if (!open) return null;
  let lastGroup = "";
  return <div className="palette-layer" onMouseDown={event => { if (event.target === event.currentTarget) setOpen(false); }}>
    <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette" onKeyDown={onKeyDown}>
      <div className="palette-search">
        <Search size={18} aria-hidden="true" />
        <input ref={inputRef} value={query} onChange={event => setQuery(event.target.value)} placeholder="Jump to a page, or type a question…"
          role="combobox" aria-expanded="true" aria-controls="palette-list" aria-autocomplete="list"
          aria-activedescendant={results[index] ? `palette-${results[index].id}` : undefined} aria-label="Search commands" />
        <kbd>Esc</kbd>
      </div>
      <ul ref={listRef} id="palette-list" role="listbox" aria-label="Commands" className="palette-list">
        {results.length === 0 && <li className="palette-empty" role="presentation">No match. Try “stock” or “invoices”.</li>}
        {results.map((command, i) => {
          const heading = command.group !== lastGroup ? command.group : null;
          lastGroup = command.group;
          const Icon = command.icon;
          return <li key={command.id} role="presentation">
            {heading && <span className="palette-group" aria-hidden="true">{heading}</span>}
            <div id={`palette-${command.id}`} role="option" aria-selected={i === index} data-index={i}
              className={`palette-item${i === index ? " active" : ""}`} onMouseMove={() => setIndex(i)} onClick={() => choose(command)}>
              <Icon size={17} aria-hidden="true" />
              <span>{command.label}</span>
              {command.hint && <kbd aria-hidden="true">{command.hint}</kbd>}
              {i === index && <ArrowRight className="palette-go" size={15} aria-hidden="true" />}
            </div>
          </li>;
        })}
      </ul>
      <footer className="palette-foot" aria-hidden="true">
        <span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd><CornerDownLeft size={11} /></kbd> open</span><span><kbd>G</kbd> then a letter to jump</span>
      </footer>
    </div>
  </div>;
}
