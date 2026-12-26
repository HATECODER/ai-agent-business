import {
  BadgeDollarSign, Bot, BriefcaseBusiness, CalendarClock, ChartLine, ClipboardList, FileCheck2, FileText, Gauge, Megaphone, PhoneCall,
  MessageCircleHeart, Package, PenLine, Receipt, Search, Share2, Target, ShoppingCart, UserRoundCheck, Users, Wallet, Workflow,
  type LucideIcon,
} from "lucide-react";

/** One recognisable icon per agent id; unknown ids fall back to a robot. */
export const AGENT_ICONS: Record<string, LucideIcon> = {
  marketing: Megaphone, social_media: Share2, content: PenLine, campaign: ChartLine, seo: Search, ads: BadgeDollarSign,
  task_manager: ClipboardList, workflow: Workflow, employee_assistant: MessageCircleHeart, inventory: Package,
  procurement: ShoppingCart, appointment: CalendarClock, finance: Wallet, cashflow: Gauge, invoice_payment: Receipt,
  hr: Users, recruitment: BriefcaseBusiness, employee_performance: UserRoundCheck, lead_manager: Target, follow_up: PhoneCall, quotation: FileCheck2, drafts: FileText,
};

export const agentIcon = (id: string): LucideIcon => AGENT_ICONS[id] ?? Bot;

const NAMES: Record<string, string> = {
  marketing: "Marketing", social_media: "Social Media", content: "Content", campaign: "Campaign", seo: "SEO", ads: "Ads",
  task_manager: "Task Manager", workflow: "Workflow", employee_assistant: "Employee Assistant", inventory: "Inventory",
  procurement: "Procurement", appointment: "Appointment", finance: "Finance", cashflow: "Cash Flow",
  invoice_payment: "Invoice & Payment", hr: "HR", recruitment: "Recruitment", employee_performance: "Employee Performance",
  lead_manager: "Lead",
  quotation: "Quotation",
  follow_up: "Follow-up",
  assistant: "BizPilot Assistant", workflows: "Workflows",
};

/** Display name for an agent id ("inventory" → "Inventory Agent"). */
export function agentLabel(id: string): string {
  const name = NAMES[id] ?? id.replace(/_/gu, " ").replace(/\b\w/gu, letter => letter.toUpperCase());
  return id === "assistant" ? name : `${name} Agent`;
}
