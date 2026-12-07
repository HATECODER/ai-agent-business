export type AgentGroup = "growth" | "operations" | "finance_people";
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

export interface AgentProposal {
  id: string;
  agent_id: string;
  action_type: "create_task" | "save_draft";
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
  mode: "ai" | "deterministic" | "policy";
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

export type DraftKind = "campaign" | "content" | "social_post" | "seo" | "ad" | "workflow" | "message";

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
  campaign: "Campaign",
  content: "Content",
  social_post: "Social post",
  seo: "SEO",
  ad: "Ad copy",
  workflow: "Workflow",
  message: "Message",
};

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export const GROUP_LABELS: Record<AgentGroup, { en: string; bn: string }> = {
  growth: { en: "Growth", bn: "গ্রোথ" },
  operations: { en: "Operations", bn: "অপারেশনস" },
  finance_people: { en: "Finance & People", bn: "ফাইন্যান্স ও পিপল" },
};

export const STATUS_LABELS: Record<AgentStatus, string> = {
  live: "Live on your data",
  drafting: "Drafts only",
  planned: "Coming soon",
};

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
