import type { AppointmentRow, AppointmentsView } from "@/lib/agent-types";
import { bdt } from "@/lib/agent-types";
import { AppSidebar } from "./AppSidebar";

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
  return <div className="app-shell">
    <AppSidebar active="appointments" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">Bookings</span>
          <h1>Appointments</h1>
          <p>The next 14 days of customer appointments. Bookings, moves and cancellations happen only when you approve the Appointment agent&apos;s proposal. BizPilot never messages customers: reminders are drafts you send yourself.</p>
        </div>
        <a className="secondary-button" href="/agents/appointment">Ask Appointment agent</a>
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span><a href="/auth/login">Sign in</a> to see appointments.</span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Your role cannot see the booking calendar. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Appointments unavailable</strong><span>Try again in a minute.</span></section>}
      {state === "ready" && view && <>
        <p className="answer-meta">From {view.reference_date} · {booked} booked · Shop hours {view.shop_hours}</p>
        <section className="panel purchase-section">
          <h2>Calendar</h2>
          {rows.length === 0 && <p>No appointments in the next 14 days. Ask the Appointment agent: “Kalke bikel 4tay bridal fitting book koro”.</p>}
          {byDay(rows).map(([day, items]) => <div key={day} className="supplier-block">
            <h3>{items[0].weekday}, {day}</h3>
            <table className="supplier-table">
              <thead><tr><th>Time</th><th>Service</th><th>Customer</th><th>Status</th><th>Key</th></tr></thead>
              <tbody>{items.map(row => <tr key={row.appointment_key} className={row.status === "booked" ? "" : "muted"}>
                <td>{row.time}–{row.end_time}</td><td>{row.service}</td>
                <td>{row.customer}{row.customer_key ? ` (${row.customer_key})` : ""}</td>
                <td>{STATUS_LABELS[row.status]}</td><td>{row.appointment_key}</td>
              </tr>)}</tbody>
            </table>
          </div>)}
        </section>
        <section className="panel purchase-section">
          <h2>Services</h2>
          <table className="supplier-table">
            <thead><tr><th>Key</th><th>Service</th><th>Duration</th><th>Price</th></tr></thead>
            <tbody>{view.services.map(service => <tr key={service.service_key}>
              <td>{service.service_key}</td><td>{service.name}</td><td>{service.duration_minutes} min</td>
              <td>{service.price_minor ? bdt(service.price_minor) : "Free"}</td>
            </tr>)}</tbody>
          </table>
        </section>
      </>}
    </main>
  </div>;
}
