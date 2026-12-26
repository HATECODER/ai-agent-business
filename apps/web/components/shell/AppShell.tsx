"use client";

import { ChevronDown, LogIn, LogOut, Menu, MoreHorizontal, PanelLeftClose, PanelLeftOpen, Search, Sparkles, Users, X, ArrowLeftRight, Store } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { ROLE_LABELS, type Role } from "@/lib/workspaces";
import { SIDEBAR_COOKIE, preferenceCookie, type Account } from "@/lib/ui-prefs";
import { AskDrawer } from "../chat/AskDrawer";
import { NAV_GROUPS, TAB_ITEMS, navItem, type Section } from "./nav";
import { CommandPalette } from "./CommandPalette";
import { ThemeToggle } from "./ThemeToggle";
import { usePendingCount } from "./usePendingCount";

interface Props {
  active?: Section;
  workspaceName: string;
  roleLabel: string;
  account: Account;
  /** Render placeholders instead of the workspace name (route loading state). */
  loading?: boolean;
  children: ReactNode;
}

function roleName(value: string): string {
  return ROLE_LABELS[value as Role] ?? value;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/u).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase() || "B";
}

function secureContext(): boolean {
  return typeof window !== "undefined" && window.location.protocol === "https:";
}

function NavLinks({ active, onNavigate, pending }: { active?: Section; onNavigate?: () => void; pending: Partial<Record<Section, number | null>> }) {
  return <nav className="nav" aria-label="Main">
    {NAV_GROUPS.map(group => <div key={group.label} className="nav-group">
      <span className="nav-group-label">{group.label}</span>
      {group.items.map(item => {
        const Icon = item.icon;
        const current = item.id === active;
        const waiting = pending[item.id] ?? 0;
        return <Link key={item.id} href={item.href} prefetch={false} onClick={onNavigate}
          className={`nav-link${current ? " active" : ""}`} aria-current={current ? "page" : undefined} title={item.label}>
          <Icon className="nav-icon" size={18} aria-hidden="true" />
          <span className="nav-label">{item.label}</span>
          {waiting > 0 && <span className="nav-badge"><span aria-hidden="true">{waiting > 99 ? "99+" : waiting}</span><span className="sr-only">({waiting} waiting)</span></span>}
        </Link>;
      })}
    </div>)}
  </nav>;
}

function WorkspaceMenu({ workspaceName, roleLabel, loading }: { workspaceName: string; roleLabel: string; loading?: boolean }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);

  if (loading) return <span className="skeleton skeleton-pill" aria-hidden="true" />;
  if (!workspaceName) return null;
  return <div className="workspace-menu" ref={box}>
    <button type="button" className="workspace-button" aria-expanded={open} aria-controls="workspace-menu-panel" onClick={() => setOpen(value => !value)}>
      <span className="avatar" aria-hidden="true">{initials(workspaceName)}</span>
      <span className="workspace-text"><strong>{workspaceName}</strong><small>{roleName(roleLabel)}</small></span>
      <ChevronDown size={16} aria-hidden="true" className={`chevron${open ? " open" : ""}`} />
    </button>
    {open && <div className="menu-panel" id="workspace-menu-panel">
      <div className="menu-heading"><span className="eyebrow">Active workspace</span><strong>{workspaceName}</strong><small>{roleName(roleLabel)}</small></div>
      <a className="menu-item" href="/start"><ArrowLeftRight size={16} aria-hidden="true" />Switch workspace</a>
      <Link className="menu-item" href="/profile" prefetch={false} onClick={() => setOpen(false)}><Store size={16} aria-hidden="true" />Business profile</Link>
      <Link className="menu-item" href="/members" prefetch={false} onClick={() => setOpen(false)}><Users size={16} aria-hidden="true" />Members</Link>
    </div>}
  </div>;
}

/** The signed-in frame: sidebar (rail on tablets, drawer on phones), top bar, content and phone tab bar. */
export function AppShell({ active, workspaceName, roleLabel, account, loading, children }: Props) {
  const [drawer, setDrawer] = useState(false);
  const [ask, setAsk] = useState(false);
  const askRef = useRef<HTMLButtonElement>(null);
  const canAsk = account === "signed_in" && active !== "copilot";
  const approvals = usePendingCount("approvals", account === "signed_in");
  const inbox = usePendingCount("inbox", account === "signed_in");
  const [palette, setPalette] = useState(false);
  const pathname = usePathname();
  const current = navItem(active);

  useEffect(() => { setDrawer(false); }, [pathname]);
  useEffect(() => {
    if (!drawer) return;
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setDrawer(false); };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [drawer]);

  function toggleSidebar() {
    const root = document.documentElement;
    const collapsed = root.dataset.sidebar !== "collapsed";
    root.dataset.sidebar = collapsed ? "collapsed" : "expanded";
    document.cookie = preferenceCookie(SIDEBAR_COOKIE, collapsed ? "collapsed" : "expanded", secureContext());
  }

  return <div className={`app-shell${drawer ? " drawer-open" : ""}`}>
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar" id="app-sidebar">
      <div className="sidebar-top">
        <a className="brand" href="/dashboard">
          <span className="brand-mark" aria-hidden="true">B</span><span className="brand-name">BizPilot</span>
        </a>
        <button type="button" className="icon-button sidebar-close" aria-label="Close menu" onClick={() => setDrawer(false)}><X size={18} aria-hidden="true" /></button>
      </div>
      <NavLinks active={active} onNavigate={() => setDrawer(false)} pending={{ approvals, inbox }} />
      <div className="sidebar-footer">
        {account === "signed_in" && workspaceName && <div className="workspace-card">
          <span className="avatar" aria-hidden="true">{initials(workspaceName)}</span>
          <span className="workspace-text"><strong>{workspaceName}</strong><small>{roleName(roleLabel)}</small></span>
        </div>}
        <button type="button" className="collapse-button" onClick={toggleSidebar} aria-label="Collapse or expand sidebar">
          <PanelLeftClose className="when-expanded" size={18} aria-hidden="true" />
          <PanelLeftOpen className="when-collapsed" size={18} aria-hidden="true" />
          <span className="nav-label">Collapse</span>
        </button>
      </div>
    </aside>
    <button type="button" className="drawer-backdrop" aria-label="Close menu" tabIndex={drawer ? 0 : -1} onClick={() => setDrawer(false)} />

    <div className="app-main">
      <header className="topbar">
        <button type="button" className="icon-button menu-button" aria-label="Open menu" aria-controls="app-sidebar" aria-expanded={drawer} onClick={() => setDrawer(true)}><Menu size={20} aria-hidden="true" /></button>
        <div className="topbar-context">
          {current && <><current.icon size={16} aria-hidden="true" /><span>{current.label}</span></>}
        </div>
        <div className="topbar-actions">
          <button type="button" className="palette-trigger" aria-haspopup="dialog" onClick={() => setPalette(true)}>
            <Search size={15} aria-hidden="true" /><span>Search or jump to…</span><kbd aria-hidden="true">Ctrl K</kbd>
          </button>
          {canAsk && <button ref={askRef} type="button" className="ask-button" aria-haspopup="dialog" aria-expanded={ask} onClick={() => setAsk(true)}><Sparkles size={16} aria-hidden="true" /><span>Ask BizPilot</span></button>}
          <ThemeToggle />
          {(loading || account === "signed_in") && <WorkspaceMenu workspaceName={workspaceName} roleLabel={roleLabel} loading={loading} />}
          {account === "signed_in" && <a className="ghost-button account-link" href="/auth/logout"><LogOut size={16} aria-hidden="true" /><span>Sign out</span></a>}
          {account === "signed_out" && <a className="primary-button small account-link" href="/auth/login"><LogIn size={16} aria-hidden="true" /><span>Sign in</span></a>}
        </div>
      </header>
      <main className="main-content" id="main" tabIndex={-1}>{children}</main>
    </div>
    <CommandPalette account={account} open={palette} setOpen={setPalette} />
    {canAsk && <AskDrawer open={ask} onClose={() => setAsk(false)} returnFocus={askRef} />}

    <nav className="tabbar" aria-label="Quick">
      {TAB_ITEMS.map(item => {
        const Icon = item.icon;
        const currentTab = item.id === active;
        return <Link key={item.id} href={item.href} prefetch={false} className={`tab${currentTab ? " active" : ""}`} aria-current={currentTab ? "page" : undefined}>
          <Icon size={20} aria-hidden="true" /><span>{item.label}</span>
        </Link>;
      })}
      <button type="button" className="tab" aria-controls="app-sidebar" aria-expanded={drawer} onClick={() => setDrawer(true)}>
        <MoreHorizontal size={20} aria-hidden="true" /><span>More</span>
      </button>
    </nav>
  </div>;
}
