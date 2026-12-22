import {
  BadgeDollarSign, Bot, BriefcaseBusiness, CalendarClock, ChartLine, ClipboardList, FileText, Gauge, Megaphone,
  MessageCircleHeart, Package, PenLine, Receipt, Search, Share2, ShoppingCart, UserRoundCheck, Users, Wallet, Workflow,
  type LucideIcon,
} from "lucide-react";

/** One recognisable icon per agent id; unknown ids fall back to a robot. */
export const AGENT_ICONS: Record<string, LucideIcon> = {
  marketing: Megaphone, social_media: Share2, content: PenLine, campaign: ChartLine, seo: Search, ads: BadgeDollarSign,
  task_manager: ClipboardList, workflow: Workflow, employee_assistant: MessageCircleHeart, inventory: Package,
  procurement: ShoppingCart, appointment: CalendarClock, finance: Wallet, cashflow: Gauge, invoice_payment: Receipt,
  hr: Users, recruitment: BriefcaseBusiness, employee_performance: UserRoundCheck, drafts: FileText,
};

export const agentIcon = (id: string): LucideIcon => AGENT_ICONS[id] ?? Bot;
