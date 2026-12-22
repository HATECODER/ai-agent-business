import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** A calm placeholder when a list has nothing to show, with one next step. */
export function EmptyState({ icon: Icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  return <div className="empty-state">
    <span className="empty-icon" aria-hidden="true"><Icon size={22} /></span>
    <h3>{title}</h3>
    {children && <p>{children}</p>}
    {action}
  </div>;
}

/** A single headline number with its label first, so screen readers read "Low stock 5". */
export function MetricCard({ label, value, icon: Icon, tone = "neutral", hint }: { label: string; value: ReactNode; icon: LucideIcon; tone?: "neutral" | "brand" | "warning" | "danger"; hint?: string }) {
  return <article className={`metric-card ${tone}`}>
    <span className="metric-label">{label}</span>
    <strong className="metric-value">{value}</strong>
    {hint && <span className="metric-hint">{hint}</span>}
    <span className="metric-icon" aria-hidden="true"><Icon size={18} /></span>
  </article>;
}
