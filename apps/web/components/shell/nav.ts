import {
  Bot, CalendarDays, FileCheck2, FileText, History, Inbox, LayoutDashboard, MessageSquareText, Package, Receipt, ShieldCheck, ShoppingCart, Sparkles, Store, Target, Users, Workflow,
  type LucideIcon,
} from "lucide-react";

export type Section =
  | "dashboard" | "approvals" | "inventory" | "agents" | "drafts" | "workflows" | "purchases" | "invoices"
  | "appointments" | "leads" | "quotations" | "inbox" | "widget" | "profile" | "copilot" | "members" | "audit";

export interface NavItem { id: Section; href: string; label: string; icon: LucideIcon; }
export interface NavGroup { label: string; items: NavItem[]; }

/** One source for the sidebar, the phone drawer and the phone tab bar. */
export const NAV_GROUPS: NavGroup[] = [
  { label: "Overview", items: [
    { id: "dashboard", href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    { id: "copilot", href: "/copilot", label: "Assistant", icon: Sparkles },
    { id: "approvals", href: "/approvals", label: "Approvals", icon: ShieldCheck },
  ] },
  { label: "AI team", items: [
    { id: "agents", href: "/agents", label: "AI Agents", icon: Bot },
    { id: "drafts", href: "/drafts", label: "Drafts", icon: FileText },
    { id: "workflows", href: "/workflows", label: "Workflows", icon: Workflow },
  ] },
  { label: "Revenue", items: [
    { id: "inbox", href: "/inbox", label: "Inbox", icon: Inbox },
    { id: "leads", href: "/leads", label: "Leads", icon: Target },
    { id: "quotations", href: "/quotations", label: "Quotations", icon: FileCheck2 },
  ] },
  { label: "Business", items: [
    { id: "inventory", href: "/inventory", label: "Inventory", icon: Package },
    { id: "invoices", href: "/invoices", label: "Invoices", icon: Receipt },
    { id: "purchases", href: "/purchases", label: "Purchases", icon: ShoppingCart },
    { id: "appointments", href: "/appointments", label: "Appointments", icon: CalendarDays },
  ] },
  { label: "Settings", items: [
    { id: "profile", href: "/profile", label: "Business profile", icon: Store },
    { id: "widget", href: "/settings/widget", label: "Customer chat", icon: MessageSquareText },
    { id: "members", href: "/members", label: "Members", icon: Users },
    { id: "audit", href: "/audit", label: "Activity", icon: History },
  ] },
];

const ALL = NAV_GROUPS.flatMap(group => group.items);

/** The four most used pages on a phone; everything else is under "More". */
export const TAB_ITEMS: NavItem[] = (["dashboard", "copilot", "agents", "inventory"] as Section[])
  .map(id => ALL.find(item => item.id === id) as NavItem);

export function navItem(id: Section | undefined): NavItem | undefined {
  return ALL.find(item => item.id === id);
}
