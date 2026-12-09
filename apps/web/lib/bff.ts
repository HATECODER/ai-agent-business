import "server-only";

import { merchantInventoryItem, type InventoryItem } from "./inventory";
import { getAuth0Client } from "./auth0";
import { hasCompleteBffConfiguration, readBffConfig } from "./bff-config";
import type { ClaimBody, PaymentClaim, PaymentSettings, PublicInvoice } from "./pay";
import type { AgentCard, BusinessProfileInput, ChatBody, ConversationSummary, Draft, ProfileView, PurchasesView, AppointmentsView, InvoiceList, InvoiceView, WorkflowList, WorkflowRuleBody, WorkflowRuleType } from "./agent-types";

export interface WorkspaceSession {
  workspace_id: string;
  role: string;
  permission_version: number;
  permissions: string[];
}

export interface CopilotAnswer {
  question_type: "restock" | "restock_proposal" | "finance" | "inactive_customers" | "tasks";
  answer: string;
  sources: { label: string; value: string }[];
  reference_date: string;
  language: "English" | "Bangla" | "Banglish";
  mode: "deterministic";
  limitations: string[];
  proposal_items: {
    sku: string;
    product: string;
    variant: string;
    location: string;
    current_quantity: number;
    low_stock_threshold: number;
    suggested_quantity: number;
    source: string;
    observed_at: string;
  }[];
}

interface ApiInventoryItem extends InventoryItem {
  inventory_id: string;
  product_id: string;
  variant_id: string;
  location_id: string;
  is_low_stock: boolean;
  base_price_minor: number | null;
  currency: string | null;
  record_version: number;
  source_kind: string;
  source_version: string | null;
}

interface ApiInventoryPage {
  items: ApiInventoryItem[];
  next_cursor: string | null;
  limit: number;
}

interface InventoryPage {
  items: InventoryItem[];
  next_cursor: string | null;
  limit: number;
}

export type WorkspaceLoad =
  | { state: "configuration"; workspaceName: string }
  | { state: "signed_out"; workspaceName: string }
  | { state: "denied"; workspaceName: string }
  | { state: "unavailable"; workspaceName: string }
  | {
      state: "ready";
      workspaceName: string;
      workspace: WorkspaceSession;
      inventory: InventoryPage;
    };

// Render free services can need around a minute to wake after inactivity.
// Keep the first authenticated page load alive long enough to complete that
// cold start; subsequent requests return normally once the API is warm.
const REQUEST_TIMEOUT_MS = 65_000;

export function apiHeaders(token: string, workspaceId: string): HeadersInit {
  return {
    Accept: "application/json",
    Authorization: `Bearer ${token}`,
    "X-BizPilot-Tenant": workspaceId,
  };
}

async function apiFetch(path: string, token: string, workspaceId: string, init?: RequestInit): Promise<Response> {
  const config = readBffConfig();
  return fetch(new URL(path, config.apiBaseUrl), {
    ...init,
    cache: "no-store",
    headers: {
      ...apiHeaders(token, workspaceId),
      ...init?.headers,
    },
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
}

export async function loadInventoryWorkspace(): Promise<WorkspaceLoad> {
  if (!hasCompleteBffConfiguration()) {
    return { state: "configuration", workspaceName: "Merchant workspace" };
  }
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };

  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, inventoryResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/inventory?limit=100", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(inventoryResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !inventoryResponse.ok) {
      return { state: "unavailable", workspaceName: config.workspaceName };
    }
    const workspace = (await workspaceResponse.json()) as WorkspaceSession;
    const apiInventory = (await inventoryResponse.json()) as ApiInventoryPage;
    const inventory: InventoryPage = {
      limit: apiInventory.limit,
      next_cursor: apiInventory.next_cursor,
      items: apiInventory.items.map(merchantInventoryItem),
    };
    return { state: "ready", workspaceName: config.workspaceName, workspace, inventory };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export async function forwardInventoryPreview(file: File): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }
  try {
    const { token } = await auth0.getAccessToken();
    const body = new FormData();
    body.set("file", file, file.name);
    const upstream = await apiFetch(
      "/api/v1/inventory/imports/preview",
      token,
      config.workspaceId,
      { method: "POST", body },
    );
    const contentType = upstream.headers.get("content-type") ?? "application/json";
    const payload = await upstream.arrayBuffer();
    return new Response(payload, {
      status: upstream.status,
      headers: { "Content-Type": contentType, "Cache-Control": "no-store" },
    });
  } catch {
    return Response.json({ detail: "Import preview unavailable." }, { status: 503 });
  }
}

export async function forwardCopilotQuery(message: string): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch("/api/v1/copilot/query", token, config.workspaceId, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    const payload = await upstream.arrayBuffer();
    return new Response(payload, { status: upstream.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ detail: "Copilot unavailable." }, { status: 503 });
  }
}

export type AgentsLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; agents: AgentCard[] };

export async function loadAgentsWorkspace(): Promise<AgentsLoad> {
  if (!hasCompleteBffConfiguration()) {
    return { state: "configuration", workspaceName: "Merchant workspace" };
  }
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, agentsResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/agents", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(agentsResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !agentsResponse.ok) {
      return { state: "unavailable", workspaceName: config.workspaceName };
    }
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      agents: (await agentsResponse.json()) as AgentCard[],
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

async function forwardJson(path: string, body: unknown, unavailable: string, method: "POST" | "PUT" = "POST"): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch(path, token, config.workspaceId, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const payload = await upstream.arrayBuffer();
    return new Response(payload, {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return Response.json({ detail: unavailable }, { status: 503 });
  }
}

export function forwardAssistantChat(body: ChatBody): Promise<Response> {
  return forwardJson("/api/v1/assistant/chat", body, "Assistant unavailable.");
}

export function forwardAgentChat(agentId: string, body: ChatBody): Promise<Response> {
  return forwardJson(`/api/v1/agents/${encodeURIComponent(agentId)}/chat`, body, "Agent unavailable.");
}

async function getJson<T>(path: string): Promise<T | null> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) return null;
  try {
    const { token } = await auth0.getAccessToken();
    const response = await apiFetch(path, token, config.workspaceId);
    return response.ok ? ((await response.json()) as T) : null;
  } catch {
    return null;
  }
}

/** Recent conversations for one agent; an empty list when unavailable. */
export async function loadConversations(agentId: string): Promise<ConversationSummary[]> {
  if (!hasCompleteBffConfiguration()) return [];
  const result = await getJson<{ conversations: ConversationSummary[] }>(
    `/api/v1/agents/${encodeURIComponent(agentId)}/conversations`,
  );
  return result?.conversations ?? [];
}

export async function forwardConversation(conversationId: string): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, token, config.workspaceId);
    return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ detail: "Conversation unavailable." }, { status: 503 });
  }
}

export type DraftsLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; drafts: Draft[] };

export async function loadDraftsWorkspace(): Promise<DraftsLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, draftsResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/drafts?include_archived=true", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(draftsResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !draftsResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      drafts: ((await draftsResponse.json()) as { drafts: Draft[] }).drafts,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardDraftArchive(draftId: string): Promise<Response> {
  return forwardJson(`/api/v1/drafts/${encodeURIComponent(draftId)}/archive`, undefined, "Drafts unavailable.");
}

export function forwardProposalDecision(proposalId: string, decision: "approve" | "reject"): Promise<Response> {
  return forwardJson(`/api/v1/proposals/${encodeURIComponent(proposalId)}/${decision}`, undefined, "Approvals unavailable.");
}

export type ProfileLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; view: ProfileView; payment: PaymentSettings | null };

export async function loadProfileWorkspace(): Promise<ProfileLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, profileResponse, paymentResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/business-profile", token, config.workspaceId),
      apiFetch("/api/v1/payment-settings", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(profileResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !profileResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      view: (await profileResponse.json()) as ProfileView,
      payment: paymentResponse.ok ? (await paymentResponse.json()) as PaymentSettings : null,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardProfileSave(body: BusinessProfileInput): Promise<Response> {
  return forwardJson("/api/v1/business-profile", body, "Business profile unavailable.", "PUT");
}

export type WorkflowsLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; list: WorkflowList };

export async function loadWorkflowsWorkspace(): Promise<WorkflowsLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, listResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/workflows", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(listResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !listResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      list: (await listResponse.json()) as WorkflowList,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardWorkflowSave(ruleType: WorkflowRuleType, body: WorkflowRuleBody): Promise<Response> {
  return forwardJson(`/api/v1/workflows/${encodeURIComponent(ruleType)}`, body, "Workflows unavailable.", "PUT");
}

export function forwardWorkflowRun(): Promise<Response> {
  return forwardJson("/api/v1/workflows/run", undefined, "Workflows unavailable.");
}

export type PurchasesLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; view: PurchasesView };

export async function loadPurchasesWorkspace(): Promise<PurchasesLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/purchases?include_archived=true", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      view: (await viewResponse.json()) as PurchasesView,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardPurchaseArchive(draftId: string): Promise<Response> {
  return forwardJson(`/api/v1/purchases/${encodeURIComponent(draftId)}/archive`, undefined, "Purchases unavailable.");
}

export type AppointmentsLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; view: AppointmentsView };

export async function loadAppointmentsWorkspace(): Promise<AppointmentsLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch("/api/v1/appointments?days=14", token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    return {
      state: "ready",
      workspaceName: config.workspaceName,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      view: (await viewResponse.json()) as AppointmentsView,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export type InvoicesLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; list: InvoiceList | null; invoice: InvoiceView | null; claims: PaymentClaim[] };

/** The invoice list, or one invoice when orderKey is given (validated by the caller). */
export async function loadInvoicesWorkspace(orderKey?: string): Promise<InvoicesLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const { token } = await auth0.getAccessToken();
    const path = orderKey ? `/api/v1/invoices/${encodeURIComponent(orderKey)}` : "/api/v1/invoices";
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, config.workspaceId),
      apiFetch(path, token, config.workspaceId),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: config.workspaceName };
    }
    if (viewResponse.status === 404) return { state: "not_found", workspaceName: config.workspaceName };
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: config.workspaceName };
    const workspace = (await workspaceResponse.json()) as WorkspaceSession;
    if (orderKey) return { state: "ready", workspaceName: config.workspaceName, workspace, list: null, invoice: (await viewResponse.json()) as InvoiceView, claims: [] };
    const claimsResponse = await apiFetch("/api/v1/payment-claims", token, config.workspaceId);
    const claims = claimsResponse.ok ? ((await claimsResponse.json()) as { claims: PaymentClaim[] }).claims : [];
    return { state: "ready", workspaceName: config.workspaceName, workspace, list: (await viewResponse.json()) as InvoiceList, invoice: null, claims };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardImportApplyProposal(previewId: string): Promise<Response> {
  return forwardJson(`/api/v1/inventory/imports/${encodeURIComponent(previewId)}/propose-apply`, undefined, "Import unavailable.");
}

export function forwardPayLink(orderKey: string): Promise<Response> {
  return forwardJson(`/api/v1/invoices/${encodeURIComponent(orderKey)}/pay-link`, undefined, "Pay links unavailable.");
}

export function forwardPaymentSettings(body: PaymentSettings): Promise<Response> {
  return forwardJson("/api/v1/payment-settings", body, "Payment settings unavailable.", "PUT");
}

export function forwardClaimDecision(claimId: string, decision: "propose" | "dismiss"): Promise<Response> {
  return forwardJson(`/api/v1/payment-claims/${encodeURIComponent(claimId)}/${decision}`, undefined, "Payment reports unavailable.");
}

/** Public pay page calls: no login and no workspace header; the link token is the only key. */
async function publicApiPost(path: string, body: unknown): Promise<Response> {
  const config = readBffConfig();
  return fetch(new URL(path, config.apiBaseUrl), {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
}

export type PublicInvoiceLoad = { state: "ready"; invoice: PublicInvoice } | { state: "not_found" | "busy" | "unavailable" };

export async function loadPublicInvoice(token: string): Promise<PublicInvoiceLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "unavailable" };
  try {
    const response = await publicApiPost("/api/v1/public/pay/invoice", { token });
    if (response.status === 404) return { state: "not_found" };
    if (response.status === 429) return { state: "busy" };
    if (!response.ok) return { state: "unavailable" };
    return { state: "ready", invoice: (await response.json()) as PublicInvoice };
  } catch {
    return { state: "unavailable" };
  }
}

export async function forwardPublicClaim(token: string, body: ClaimBody): Promise<Response> {
  try {
    const upstream = await publicApiPost("/api/v1/public/pay/claim", { token, ...body });
    return new Response(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return Response.json({ detail: "This page is unavailable right now." }, { status: 503 });
  }
}
