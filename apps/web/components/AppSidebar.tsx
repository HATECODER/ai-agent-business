type Section = "inventory" | "agents" | "drafts" | "workflows" | "purchases" | "invoices" | "appointments" | "profile" | "copilot" | "members";

interface Props { active: Section; workspaceName: string; roleLabel: string; }

const LINKS: { id: Section; href: string; icon: string; label: string }[] = [
  { id: "agents", href: "/agents", icon: "A", label: "AI Agents" },
  { id: "drafts", href: "/drafts", icon: "D", label: "Drafts" },
  { id: "workflows", href: "/workflows", icon: "W", label: "Workflows" },
  { id: "purchases", href: "/purchases", icon: "$", label: "Purchases" },
  { id: "invoices", href: "/invoices", icon: "N", label: "Invoices" },
  { id: "appointments", href: "/appointments", icon: "T", label: "Appointments" },
  { id: "profile", href: "/profile", icon: "P", label: "Business profile" },
  { id: "inventory", href: "/inventory", icon: "I", label: "Inventory" },
  { id: "copilot", href: "/copilot", icon: "C", label: "Assistant" },
  { id: "members", href: "/members", icon: "M", label: "Members" },
];

export function AppSidebar({ active, workspaceName, roleLabel }: Props) {
  return <aside className="sidebar" aria-label="Main navigation">
    <a className="brand" href="/agents" aria-label="BizPilot home"><span className="brand-mark">B</span><span>BizPilot</span></a>
    <nav>
      {LINKS.map(link => link.id === active
        ? <a key={link.id} className="nav-link active" href={link.href} aria-current="page"><span aria-hidden="true">{link.icon}</span> {link.label}</a>
        : <a key={link.id} className="nav-link" href={link.href}><span aria-hidden="true">{link.icon}</span> {link.label}</a>)}
    </nav>
    <div className="workspace-card"><span className="eyebrow">Active workspace</span><strong>{workspaceName}</strong><span>{roleLabel}</span><a className="workspace-switch" href="/start">Switch workspace</a></div>
  </aside>;
}
