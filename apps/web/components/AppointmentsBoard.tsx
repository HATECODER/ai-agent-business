import type { AppointmentRow, AppointmentsView } from "@/lib/agent-types";
import { bdt } from "@/lib/agent-types";
import { Bot, CalendarCheck, CalendarDays, Clock } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";
import { EmptyState, MetricCard } from "./ui/EmptyState";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  view: AppointmentsView | null;
}

const STATUS_LABELS: Record<AppointmentRow["status"], string> = {
  booked: "Booked",
  completed: "Completed",
  cancelled: "Cancelled",
  no_show: "No-show",
};

function byDay(rows: AppointmentRow[]): [string, AppointmentRow[]][] {
  const days = new Map<string, AppointmentRow[]>();
  for (const row of rows) days.set(row.date, [...(days.get(row.date) ?? []), row]);
  return [...days.entries()];
}

export function AppointmentsBoard({ workspaceName, roleLabel, state, view }: Props) {
  const rows = view?.appointments ?? [];
  const booked = rows.filter(row => row.status === "booked").length;
  return <AppShell active="appointments" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={CalendarDays} eyebrow="Bookings" title="Appointments"
        description="The next 14 days of customer appointments. Bookings, moves and cancellations happen only when you approve the Appointment agent's proposal. BizPilot never messages customers: reminders are drafts you send yourself."
        actions={<a className="secondary-button" href="/agents/appointment"><Bot size={16} aria-hidden="true" />Ask Appointment agent</a>} />
      <StateNotice state={state} subject="appointments" title="Appointments" denied="Your role cannot see the booking calendar." />
      {state === "ready" && view && <>
        <section className="metric-grid" aria-label="Appointment summary">
          <MetricCard label="Booked" value={booked} icon={CalendarCheck} tone="brand" hint={`From ${view.reference_date}`} />
          <MetricCard label="Services" value={view.services.length} icon={CalendarDays} />
          <MetricCard label="Shop hours" value={<span className="metric-small">{view.shop_hours}</span>} icon={Clock} />
        </section>
        <section className="panel purchase-section">
          <h2>Calendar</h2>
          {rows.length === 0 && <EmptyState icon={CalendarDays} title="No appointments in the next 14 days">Ask the Appointment agent: “Kalke bikel 4tay bridal fitting book koro”.</EmptyState>}
          {byDay(rows).map(([day, items]) => <div key={day} className="supplier-block">
            <h3>{items[0].weekday}, {day}</h3>
            <div className="table-scroll"><table className="supplier-table">
              <thead><tr><th>Time</th><th>Service</th><th>Customer</th><th>Status</th><th>Key</th></tr></thead>
              <tbody>{items.map(row => <tr key={row.appointment_key} className={row.status === "booked" ? "" : "muted"}>
                <td>{row.time}–{row.end_time}</td><td>{row.service}</td>
                <td>{row.customer}{row.customer_key ? ` (${row.customer_key})` : ""}</td>
                <td>{STATUS_LABELS[row.status]}</td><td>{row.appointment_key}</td>
              </tr>)}</tbody>
            </table></div>
          </div>)}
        </section>
        <section className="panel purchase-section">
          <h2>Services</h2>
          <div className="table-scroll"><table className="supplier-table">
            <thead><tr><th>Key</th><th>Service</th><th>Duration</th><th>Price</th></tr></thead>
            <tbody>{view.services.map(service => <tr key={service.service_key}>
              <td>{service.service_key}</td><td>{service.name}</td><td>{service.duration_minutes} min</td>
              <td>{service.price_minor ? bdt(service.price_minor) : "Free"}</td>
            </tr>)}</tbody>
          </table></div>
        </section>
      </>}
  </AppShell>;
}
