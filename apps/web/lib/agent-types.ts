export type AgentGroup = "growth" | "revenue" | "operations" | "finance_people";
export type AgentStatus = "live" | "drafting" | "planned";

export interface AgentCard {
  id: string;
  group: AgentGroup;
  name_en: string;
  name_bn: string;
  description: string;
  status: AgentStatus;
  available: boolean;
  examples: string[];
  data_needed: string;
}

export type ProposalAction = "create_task" | "save_draft" | "update_task" | "adjust_stock" | "set_workflow_rule" | "draft_purchase_order" | "book_appointment" | "change_appointment" | "record_payment" | "request_leave" | "apply_inventory_import" | "update_lead" | "draft_quotation" | "convert_quotation";

/** The permission the API requires to approve each action (mirrors backend actions.py). */
export const APPROVAL_PERMISSION: Record<ProposalAction, string> = {
  create_task: "approvals.operations.approve",
  update_task: "approvals.operations.approve",
  save_draft: "approvals.campaign_draft.approve",
  adjust_stock: "inventory.adjust",
  set_workflow_rule: "approvals.operations.approve",
  draft_purchase_order: "approvals.operations.approve",
  book_appointment: "approvals.operations.approve",
  change_appointment: "approvals.operations.approve",
  record_payment: "finance.payment.record",
  request_leave: "people.manage",
  apply_inventory_import: "inventory.adjust",
  update_lead: "leads.manage",
  draft_quotation: "quotes.approve",
  convert_quotation: "quotes.approve",
};

export const ACTION_LABELS: Record<ProposalAction, string> = {
  create_task: "Create task",
  save_draft: "Save draft",
  update_task: "Update task",
  adjust_stock: "Adjust stock",
  set_workflow_rule: "Workflow rule",
  draft_purchase_order: "Purchase order draft",
  book_appointment: "Book appointment",
  change_appointment: "Change appointment",
  record_payment: "Record payment",
  request_leave: "Leave request",
  apply_inventory_import: "Apply CSV import",
  update_lead: "Update lead",
  draft_quotation: "Quotation",
  convert_quotation: "Quotation to order",
};

export function approvableActions(permissions: string[]): ProposalAction[] {
  return (Object.keys(APPROVAL_PERMISSION) as ProposalAction[]).filter(a => permissions.includes(APPROVAL_PERMISSION[a]));
}

export interface AgentProposal {
  id: string;
  agent_id: string;
  action_type: ProposalAction;
  payload: Record<string, unknown>;
  status: "pending" | "executing" | "succeeded" | "failed" | "rejected" | "expired";
  created_at: string;
  expires_at: string;
  result: Record<string, unknown> | null;
}

export interface AgentReply {
  agent_id: string;
  conversation_id: string | null;
  answer: string;
  language: "English" | "Bangla" | "Banglish";
  mode: "ai" | "deterministic" | "offline" | "policy";
  reference_date: string;
  sources: { label: string; value: string }[];
  proposals: AgentProposal[];
  limitations: string[];
}

export interface ConversationSummary {
  id: string;
  agent_id: string;
  title: string;
  updated_at: string;
}

export interface StoredMessage {
  role: "user" | "assistant";
  content: string;
  metadata: {
    agent_id?: string;
    language?: AgentReply["language"];
    mode?: AgentReply["mode"];
    reference_date?: string;
    sources?: AgentReply["sources"];
    proposals?: AgentProposal[];
  };
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: StoredMessage[];
}

export type DraftKind = "campaign" | "content" | "social_post" | "seo" | "ad" | "workflow" | "message" | "job_post" | "follow_up";

export interface Draft {
  id: string;
  agent_id: string;
  kind: DraftKind;
  title: string;
  body: string;
  channel: string | null;
  status: "draft" | "archived";
  created_at: string;
}

export const DRAFT_KIND_LABELS: Record<DraftKind, string> = {
  follow_up: "Follow-up message",
  campaign: "Campaign",
  content: "Content",
  social_post: "Social post",
  seo: "SEO",
  ad: "Ad copy",
  workflow: "Workflow",
  message: "Message",
  job_post: "Job post",
};

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export const GROUP_LABELS: Record<AgentGroup, { en: string; bn: string }> = {
  growth: { en: "Growth", bn: "গ্রোথ" },
  revenue: { en: "Revenue", bn: "রেভিনিউ" },
  operations: { en: "Operations", bn: "অপারেশনস" },
  finance_people: { en: "Finance & People", bn: "ফাইন্যান্স ও পিপল" },
};

export const STATUS_LABELS: Record<AgentStatus, string> = {
  live: "Live on your data",
  drafting: "Drafts only",
  planned: "Coming soon",
};

/** The BizPilot Assistant: routes each question to one of the agents above. */
export const ASSISTANT_ID = "assistant";

export const AGENT_ID_PATTERN = /^[a-z_]{2,40}$/;
export const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const MAX_MESSAGE_CHARS = 1000;
export const MAX_HISTORY_TURNS = 12;

export interface ChatBody { message: string; history: ChatTurn[]; conversation_id?: string }

/** Validate a chat request body in the BFF before it reaches the API. */
export function parseChatBody(payload: unknown): ChatBody | null {
  if (typeof payload !== "object" || payload === null) return null;
  const { message, history, conversation_id } = payload as { message?: unknown; history?: unknown; conversation_id?: unknown };
  if (conversation_id !== undefined && conversation_id !== null && (typeof conversation_id !== "string" || !UUID_PATTERN.test(conversation_id))) return null;
  if (typeof message !== "string") return null;
  const trimmed = message.trim();
  if (trimmed.length < 2 || message.length > MAX_MESSAGE_CHARS) return null;
  const turns: ChatTurn[] = [];
  if (history !== undefined) {
    if (!Array.isArray(history) || history.length > MAX_HISTORY_TURNS) return null;
    for (const turn of history) {
      if (typeof turn !== "object" || turn === null) return null;
      const { role, content } = turn as { role?: unknown; content?: unknown };
      if ((role !== "user" && role !== "assistant") || typeof content !== "string" || content.length > 4000) return null;
      turns.push({ role, content });
    }
  }
  const body: ChatBody = { message: trimmed, history: turns };
  if (typeof conversation_id === "string") body.conversation_id = conversation_id;
  return body;
}

// ── business profile ─────────────────────────────────────────────────────────

export const PROFILE_TONES = ["friendly", "professional", "playful"] as const;
export const PROFILE_LANGUAGES = ["match", "bangla", "banglish", "english"] as const;
export const PROFILE_CHANNELS = ["facebook", "instagram", "whatsapp", "website", "daraz", "shop"] as const;
export type ProfileTone = (typeof PROFILE_TONES)[number];
export type ProfileLanguage = (typeof PROFILE_LANGUAGES)[number];
export type ProfileChannel = (typeof PROFILE_CHANNELS)[number];

export interface BusinessProfileInput {
  shop_name: string;
  tagline: string;
  tone: ProfileTone;
  draft_language: ProfileLanguage;
  channels: ProfileChannel[];
  delivery_info: string;
  payment_methods: string;
  return_policy: string;
  contact_info: string;
  hashtags: string;
}

export interface BusinessProfile extends BusinessProfileInput { updated_at: string | null; }

export interface ProfileView { profile: BusinessProfile | null; can_edit: boolean; }

export const PROFILE_TEXT_LIMITS = {
  shop_name: 80, tagline: 120, delivery_info: 300, payment_methods: 200,
  return_policy: 300, contact_info: 150, hashtags: 150,
} as const;

export function parseProfileBody(payload: unknown): BusinessProfileInput | null {
  if (typeof payload !== "object" || payload === null) return null;
  const raw = payload as Record<string, unknown>;
  const text: Partial<Record<keyof typeof PROFILE_TEXT_LIMITS, string>> = {};
  for (const [key, limit] of Object.entries(PROFILE_TEXT_LIMITS) as [keyof typeof PROFILE_TEXT_LIMITS, number][]) {
    const value = raw[key] ?? "";
    if (typeof value !== "string") return null;
    const clean = value.split(/\s+/).filter(Boolean).join(" ");
    if (clean.length > limit) return null;
    text[key] = clean;
  }
  if ((text.shop_name ?? "").length < 2) return null;
  const tone = raw.tone ?? "friendly";
  const language = raw.draft_language ?? "match";
  if (!PROFILE_TONES.includes(tone as ProfileTone) || !PROFILE_LANGUAGES.includes(language as ProfileLanguage)) return null;
  const channels = raw.channels ?? [];
  if (!Array.isArray(channels) || channels.length > PROFILE_CHANNELS.length) return null;
  if (!channels.every(c => PROFILE_CHANNELS.includes(c as ProfileChannel))) return null;
  return {
    shop_name: text.shop_name ?? "", tagline: text.tagline ?? "", tone: tone as ProfileTone,
    draft_language: language as ProfileLanguage, channels: Array.from(new Set(channels as ProfileChannel[])),
    delivery_info: text.delivery_info ?? "", payment_methods: text.payment_methods ?? "",
    return_policy: text.return_policy ?? "", contact_info: text.contact_info ?? "", hashtags: text.hashtags ?? "",
  };
}

// ── workflows ────────────────────────────────────────────────────────────────

export const WORKFLOW_RULE_TYPES = ["low_stock_task", "unpaid_reminder", "inactive_winback", "daily_follow_ups"] as const;
export type WorkflowRuleType = (typeof WORKFLOW_RULE_TYPES)[number];

export interface WorkflowRule {
  rule_type: WorkflowRuleType;
  name: string;
  description: string;
  produces: string;
  enabled: boolean;
  params: Record<string, number>;
  param_name: string | null;
  param_label: string | null;
  param_min: number | null;
  param_max: number | null;
  last_run_at: string | null;
  last_run_summary: string | null;
}

export interface WorkflowList { rules: WorkflowRule[]; can_manage: boolean; }

export interface WorkflowRuleResult {
  rule_type: string;
  name: string;
  status: "proposed" | "nothing_to_do" | "skipped" | "error";
  message: string;
  proposal_ids: string[];
}

export interface WorkflowRunReply { results: WorkflowRuleResult[]; proposals: AgentProposal[]; }

export interface WorkflowRuleBody { enabled: boolean; params: Record<string, number>; }

export function isWorkflowRuleType(value: string): value is WorkflowRuleType {
  return (WORKFLOW_RULE_TYPES as readonly string[]).includes(value);
}

export function parseWorkflowRuleBody(payload: unknown): WorkflowRuleBody | null {
  if (typeof payload !== "object" || payload === null) return null;
  const { enabled, params } = payload as { enabled?: unknown; params?: unknown };
  if (typeof enabled !== "boolean") return null;
  const clean: Record<string, number> = {};
  if (params !== undefined) {
    if (typeof params !== "object" || params === null || Array.isArray(params)) return null;
    const entries = Object.entries(params as Record<string, unknown>);
    if (entries.length > 1) return null;
    for (const [key, value] of entries) {
      if (!/^[a-z_]{1,20}$/.test(key) || typeof value !== "number" || !Number.isInteger(value) || value < 0 || value > 365) return null;
      clean[key] = value;
    }
  }
  return { enabled, params: clean };
}

// ── purchases ────────────────────────────────────────────────────────────────

export interface SupplierProduct {
  sku: string; product: string; variant: string; unit_cost_minor: number; min_order_qty: number;
  preferred: boolean; quantity: number; low_stock_threshold: number;
}

export interface Supplier {
  supplier_key: string; name: string; phone: string; lead_time_days: number; payment_terms: string;
  products: SupplierProduct[];
}

export interface PurchaseDraftLine {
  line_no: number; sku: string; product_name: string; quantity: number; unit_cost_minor: number; line_total_minor: number;
}

export interface PurchaseDraft {
  id: string; po_key: string; supplier_key: string; supplier: string; supplier_phone: string;
  status: "draft" | "archived"; note: string; total_minor: number; created_at: string;
  lines: PurchaseDraftLine[]; text: string;
}

export interface PurchasesView { suppliers: Supplier[]; drafts: PurchaseDraft[]; }

export function bdt(minor: number): string {
  return `BDT ${Math.round(minor / 100).toLocaleString("en-US")}`;
}

export interface BookingService { service_key: string; name: string; duration_minutes: number; price_minor: number; }
export interface AppointmentRow {
  appointment_key: string; date: string; weekday: string; time: string; end_time: string;
  service: string; service_key: string; customer: string; customer_key: string | null;
  status: "booked" | "completed" | "cancelled" | "no_show"; note: string;
}
export interface AppointmentsView { reference_date: string; shop_hours: string; services: BookingService[]; appointments: AppointmentRow[]; }

export const ORDER_KEY_PATTERN = /^[A-Za-z0-9-]{1,120}$/;
export interface InvoiceLine { line_no: number; sku: string; product: string; quantity: number; unit_price_bdt: number; line_total_bdt: number; }
export interface InvoicePayment { payment_key: string; paid_on: string; method: string; amount_bdt: number; }
export interface InvoiceView {
  invoice_number: string; order_key: string; order_date: string; status: string;
  customer_key: string; customer_name: string | null; lines: InvoiceLine[];
  total_bdt: number; received_bdt: number; outstanding_bdt: number; payments: InvoicePayment[]; text: string;
}
export interface InvoiceRow {
  invoice_number: string; order_key: string; order_date: string; status: string; customer_key: string;
  total_bdt: number; received_bdt: number; outstanding_bdt: number;
}
export interface InvoiceList { reference_date: string; invoices: InvoiceRow[]; }
