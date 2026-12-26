import {
  AlertTriangle, ArrowRight, CalendarClock, CalendarDays, CircleDollarSign, ClipboardCheck, FileText,
  LayoutDashboard, MessageSquareText, PackageCheck, PhoneCall, Receipt, ShieldCheck, Sparkles, Workflow, type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import type { ProposalAction } from "@/lib/agent-types";
import { DRAFT_KIND_LABELS } from "@/lib/agent-types";
import type { DashboardData } from "@/lib/bff";
import { collections, dayPlan, pendingFirst, percent, recentDrafts, stockHealth, taka, workflowsOn, type Section } from "@/lib/dashboard";
import { minutesText } from "@/lib/inbox";
import { accountFor } from "@/lib/ui-prefs";
import { FollowUps } from "./FollowUps";
import { ProposalCard } from "./ProposalCard";
import { AppShell } from "./shell/AppShell";
import { CountUp } from "./ui/CountUp";
import { EmptyState } from "./ui/EmptyState";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  data: DashboardData | null;
  approvable: ProposalAction[];
  canLogLeads: boolean;
  greeting: { en: string; bn: string };
  dateLabel: string;
}

const ASK_PROMPTS = [
  "Which products should I restock this week?",
  "Kar kach theke koto taka pabo?",
  "এই মাসে কোন প্রোডাক্ট সবচেয়ে বেশি বিক্রি হয়েছে?",
];

function Kpi({ href, label, icon: Icon, tone, children, hint }: { href: string; label: string; icon: LucideIcon; tone: string; children: ReactNode; hint: string }) {
  return <a className={`metric-card kpi ${tone}`} href={href}>
    <span className="metric-label">{label}</span>
    <strong className="metric-value">{children}</strong>
    <span className="metric-hint">{hint}</span>
    <span className="metric-icon" aria-hidden="true"><Icon size={18} /></span>
    <ArrowRight className="kpi-arrow" size={16} aria-hidden="true" />
  </a>;
}

function Card({ title, icon: Icon, action, children, className = "" }: { title: string; icon: LucideIcon; action?: { href: string; label: string }; children: ReactNode; className?: string }) {
  return <section className={`panel dash-card ${className}`} aria-label={title}>
    <header className="dash-card-head">
      <h2><span className="dash-card-icon" aria-hidden="true"><Icon size={16} /></span>{title}</h2>
      {action && <a className="text-link" href={action.href}>{action.label}<ArrowRight size={14} aria-hidden="true" /></a>}
    </header>
    <div className="dash-card-body">{children}</div>
  </section>;
}

function Unavailable<T>({ section, children }: { section: Section<T>; children: (data: T) => ReactNode }) {
  if (section.status === "denied") return <p className="muted-small dash-muted">Not part of your role in this workspace.</p>;
  if (section.status === "unavailable") return <p className="muted-small dash-muted">Couldn&apos;t load this right now. Refresh to try again.</p>;
  return <>{children(section.data)}</>;
}

/** A 100-unit-wide stacked bar drawn with SVG attributes, so the strict CSP needs no inline styles. */
function StockBar({ inStock, low, out }: { inStock: number; low: number; out: number }) {
  const total = Math.max(inStock + low + out, 1);
  const a = (inStock / total) * 100; const b = (low / total) * 100; const c = (out / total) * 100;
  return <svg className="stock-bar" viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label={`${inStock} in stock, ${low} low, ${out} out of stock`}>
    <rect className="seg-ok" x="0" y="0" width={a} height="10" />
    <rect className="seg-low" x={a} y="0" width={b} height="10" />
    <rect className="seg-out" x={a + b} y="0" width={c} height="10" />
  </svg>;
}

/** Collected share of everything invoiced, as a ring. */
function CollectRing({ value }: { value: number }) {
  const r = 26; const length = 2 * Math.PI * r;
  return <svg className="collect-ring" viewBox="0 0 64 64" role="img" aria-label={`${value}% collected`}>
    <circle className="ring-track" cx="32" cy="32" r={r} />
    <circle className="ring-value" cx="32" cy="32" r={r} strokeDasharray={`${(value / 100) * length} ${length}`} transform="rotate(-90 32 32)" />
    <text x="32" y="36" textAnchor="middle" className="ring-text">{value}%</text>
  </svg>;
}

export function Dashboard({ workspaceName, roleLabel, state, data, approvable, canLogLeads, greeting, dateLabel }: Props) {
  const ready = state === "ready" && data;
  const stock = ready && data.inventory.status === "ready" ? stockHealth(data.inventory.data) : null;
  const money = ready && data.invoices.status === "ready" ? collections(data.invoices.data) : null;
  const pending = ready && data.proposals.status === "ready" ? data.proposals.data.filter(p => p.status === "pending") : null;
  const plan = ready && data.appointments.status === "ready" ? dayPlan(data.appointments.data) : null;

  return <AppShell active="dashboard" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
    <PageHeader icon={LayoutDashboard} eyebrow={dateLabel}
      title={<>{greeting.en} <span className="bn">{greeting.bn}</span></>}
      description={ready ? <>Here is what needs you today in <strong>{workspaceName}</strong>. Numbers come straight from your data.</> : "Your shop at a glance."}
      actions={ready ? <a className="primary-button" href="/copilot"><Sparkles size={16} aria-hidden="true" />Ask BizPilot</a> : undefined} />
    <StateNotice state={state} subject="your dashboard" title="Dashboard" denied="Your account does not have access to this workspace." />

    {ready && <>
      <section className="metric-grid kpi-grid" aria-label="Today at a glance">
        <Kpi href="/invoices" label="Money to collect" icon={CircleDollarSign} tone={money?.outstanding ? "warning" : "brand"}
          hint={money ? `${money.unpaidCount} unpaid invoice${money.unpaidCount === 1 ? "" : "s"}` : "Not in your role"}>
          {money ? <CountUp value={money.outstanding} prefix="৳" /> : "—"}
        </Kpi>
        <Kpi href="/approvals" label="Waiting for you" icon={ClipboardCheck} tone={pending?.length ? "warning" : "brand"}
          hint={pending ? (pending.length ? "Approve or reject" : "All caught up") : "Not in your role"}>
          {pending ? <CountUp value={pending.length} /> : "—"}
        </Kpi>
        <Kpi href="/inventory" label="Low or out of stock" icon={AlertTriangle} tone={stock && stock.out ? "danger" : stock?.low ? "warning" : "brand"}
          hint={stock ? `${stock.out} out · ${stock.low} low of ${stock.total}` : "Not in your role"}>
          {stock ? <CountUp value={stock.low + stock.out} /> : "—"}
        </Kpi>
        <Kpi href="/appointments" label="Appointments today" icon={CalendarClock} tone="brand"
          hint={plan ? `${plan.upcoming} more booked this fortnight` : "Not in your role"}>
          {plan ? <CountUp value={plan.booked.length} /> : "—"}
        </Kpi>
      </section>

      <section className="ask-strip" aria-label="Ask BizPilot">
        <span className="ask-strip-label"><Sparkles size={16} aria-hidden="true" />Ask BizPilot</span>
        {ASK_PROMPTS.map(prompt => <a key={prompt} className="chip" href={`/copilot?q=${encodeURIComponent(prompt)}`}>{prompt}</a>)}
      </section>

      <div className="dash-grid">
        <div className="dash-col">
          <Card title="Follow up today" icon={PhoneCall} action={canLogLeads ? { href: "/agents/follow_up", label: "Ask Follow-up agent" } : undefined}>
            <Unavailable section={data.followUps}>{list => <FollowUps list={list} canLog={canLogLeads} canApproveDraft={approvable.includes("save_draft")} />}</Unavailable>
          </Card>

          <Card title="Needs your approval" icon={ShieldCheck} action={{ href: "/approvals", label: "All approvals" }}>
            <Unavailable section={data.proposals}>{proposals => {
              const top = pendingFirst(proposals);
              return top.length === 0
                ? <EmptyState icon={ShieldCheck} title="All caught up">Nothing is waiting for your approval. Agents ask here before they change anything.</EmptyState>
                : <div className="dash-proposals">{top.map(p => <ProposalCard key={p.id} initial={p} canApprove={approvable.includes(p.action_type)} />)}
                    {proposals.length > top.length && <p className="muted-small">+{proposals.length - top.length} more waiting</p>}</div>;
            }}</Unavailable>
          </Card>

          <Card title="Unpaid invoices" icon={Receipt} action={{ href: "/invoices", label: "All invoices" }}>
            <Unavailable section={data.invoices}>{list => {
              const c = collections(list);
              const collected = percent(c.received, c.invoiced);
              return <>
                <div className="collect-row">
                  <CollectRing value={collected} />
                  <dl className="collect-stats">
                    <div><dt>Invoiced</dt><dd>{taka(c.invoiced)}</dd></div>
                    <div><dt>Received</dt><dd>{taka(c.received)}</dd></div>
                    <div><dt>Still to collect</dt><dd className="warn">{taka(c.outstanding)}</dd></div>
                  </dl>
                </div>
                {c.unpaid.length === 0
                  ? <p className="muted-small">Every invoice is paid in full.</p>
                  : <ul className="row-list">{c.unpaid.map(row => <li key={row.order_key}>
                      <a href={`/invoices/${encodeURIComponent(row.order_key)}`}>
                        <span className="row-main"><strong>{row.invoice_number}</strong><small>{row.customer_key} · {row.order_date}</small></span>
                        <span className="status low_stock">{taka(row.outstanding_bdt)}</span>
                      </a>
                    </li>)}</ul>}
                <p className="muted-small">Up to {c.referenceDate}. Totals add up the invoices listed on the Invoices page.</p>
              </>;
            }}</Unavailable>
          </Card>
        </div>

        <div className="dash-col">
          <Card title="Stock health" icon={PackageCheck} action={{ href: "/inventory", label: "Inventory" }}>
            <Unavailable section={data.inventory}>{items => {
              const h = stockHealth(items);
              return <>
                <StockBar inStock={h.inStock} low={h.low} out={h.out} />
                <ul className="legend">
                  <li><span className="dot ok" aria-hidden="true" />{h.inStock} in stock</li>
                  <li><span className="dot low" aria-hidden="true" />{h.low} low</li>
                  <li><span className="dot out" aria-hidden="true" />{h.out} out</li>
                </ul>
                {h.attention.length > 0 && <ul className="row-list">{h.attention.map(item => <li key={`${item.sku}:${item.location_code}`}>
                  <div>
                    <span className="row-main"><strong>{item.product_name}</strong><small>{item.variant_name} · <code>{item.sku}</code></small></span>
                    <span className={`status ${item.quantity === 0 ? "out_of_stock" : "low_stock"}`}>{item.quantity === 0 ? "Out" : `${item.quantity} left`}</span>
                  </div>
                </li>)}</ul>}
              </>;
            }}</Unavailable>
          </Card>

          <Card title="Today" icon={CalendarDays} action={{ href: "/appointments", label: "Calendar" }}>
            <Unavailable section={data.appointments}>{view => {
              const today = dayPlan(view);
              return today.booked.length === 0
                ? <p className="muted-small">No appointments booked for {today.date}.</p>
                : <ol className="timeline">{today.booked.map(row => <li key={row.appointment_key}>
                    <span className="time">{row.time}</span>
                    <span className="row-main"><strong>{row.service}</strong><small>{row.customer} · until {row.end_time}</small></span>
                  </li>)}</ol>;
            }}</Unavailable>
          </Card>

          <Card title="Website chats" icon={MessageSquareText} action={{ href: "/inbox", label: "Inbox" }}>
            <Unavailable section={data.inbox}>{inbox => <dl className="fact-list">
              <div><dt>Need a person now</dt><dd>{inbox.open_count}</dd></div>
              <div><dt>Usual first reply, last 30 days</dt><dd>{inbox.median_first_reply_minutes === null ? "No replies yet" : minutesText(inbox.median_first_reply_minutes)}</dd></div>
            </dl>}</Unavailable>
          </Card>

          <Card title="Recent drafts" icon={FileText} action={{ href: "/drafts", label: "Drafts" }}>
            <Unavailable section={data.drafts}>{drafts => {
              const recent = recentDrafts(drafts);
              return recent.length === 0
                ? <p className="muted-small">No drafts yet. Ask the Social Media or Campaign agent to write one.</p>
                : <ul className="row-list">{recent.map(d => <li key={d.id}><a href="/drafts">
                    <span className="row-main"><strong>{d.title}</strong><small>{new Date(d.created_at).toLocaleDateString("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short" })}</small></span>
                    <span className="status-pill">{DRAFT_KIND_LABELS[d.kind]}</span>
                  </a></li>)}</ul>;
            }}</Unavailable>
            {data.workflows.status === "ready" && <p className="muted-small dash-footnote"><Workflow size={14} aria-hidden="true" />{workflowsOn(data.workflows.data)} workflow{workflowsOn(data.workflows.data) === 1 ? "" : "s"} switched on. <a href="/workflows">Run them</a></p>}
          </Card>
        </div>
      </div>
    </>}
  </AppShell>;
}
