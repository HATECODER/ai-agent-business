import "server-only";

import { merchantInventoryItem, type InventoryItem } from "./inventory";
import { getAuth0Client } from "./auth0";
import { hasCompleteBffConfiguration, readBffConfig, type BffConfig } from "./bff-config";
import type { SessionData } from "@auth0/nextjs-auth0/types";
import type { ClaimBody, PaymentClaim, PaymentSettings, PublicInvoice } from "./pay";
import type { PublicQuotation } from "./quotations";
import type { MembersView, Role, WorkspaceChoice } from "./workspaces";
import type { Section } from "./dashboard";
import type { NextActionList } from "./follow-ups";
import type { InboxView } from "./inbox";
import type { AgentCard, AgentProposal, BusinessProfileInput, ChatBody, ConversationSummary, Draft, ProfileView, PurchasesView, AppointmentsView, InvoiceList, InvoiceView, WorkflowList, WorkflowRuleBody, WorkflowRuleType } from "./agent-types";
import { approvableActions } from "./agent-types";
import type { AuditPage } from "./audit";
import type { CustomerShop, CustomerShopView, LinkKind } from "./customer-area";
import { fetchAllInventory, relayJson } from "./bff-relay";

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

export async function apiFetch(path: string, token: string, workspaceId: string, init?: RequestInit): Promise<Response> {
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

export interface ActiveWorkspace {
  id: string;
  name: string;
}

const WORKSPACE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

/** The workspace chosen in this session (stored server-side), else the configured default. */
export function activeWorkspace(session: SessionData | null | undefined, config: BffConfig): ActiveWorkspace {
  const chosen = session?.bizpilotWorkspace as Partial<ActiveWorkspace> | undefined;
  if (chosen && typeof chosen.id === "string" && WORKSPACE_ID.test(chosen.id) && typeof chosen.name === "string" && chosen.name.length <= 80) {
    return { id: chosen.id, name: chosen.name };
  }
  return { id: config.workspaceId, name: config.workspaceName };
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, inventoryResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      fetchAllInventory(path => apiFetch(path, token, ws.id)),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(inventoryResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !inventoryResponse.ok) {
      return { state: "unavailable", workspaceName: ws.name };
    }
    const workspace = (await workspaceResponse.json()) as WorkspaceSession;
    const apiInventory = (await inventoryResponse.json()) as ApiInventoryPage;
    const inventory: InventoryPage = {
      limit: apiInventory.limit,
      next_cursor: apiInventory.next_cursor,
      items: apiInventory.items.map(merchantInventoryItem),
    };
    return { state: "ready", workspaceName: ws.name, workspace, inventory };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export async function forwardInventoryPreview(file: File): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }
  try {
    const { token } = await auth0.getAccessToken();
    const body = new FormData();
    body.set("file", file, file.name);
    const upstream = await apiFetch(
      "/api/v1/inventory/imports/preview",
      token,
      activeWorkspace(session, config).id,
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
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch("/api/v1/copilot/query", token, activeWorkspace(session, config).id, {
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

/** One page's data: the signed-in member's workspace plus one API read. */
export type PageLoad<T> =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable" | "not_found"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; view: T };

export async function loadPage<T>(path: string): Promise<PageLoad<T>> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch(path, token, ws.id),
    ]);
    if ([workspaceResponse, viewResponse].some(r => r.status === 401 || r.status === 403)) return { state: "denied", workspaceName: ws.name };
    if (viewResponse.status === 404) return { state: "not_found", workspaceName: ws.name };
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready", workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      view: (await viewResponse.json()) as T,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

/** One generated file from the API, as a download. Errors stay JSON. */
export async function forwardDownload(path: string, filename: string, type: string): Promise<Response> {
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch(path, token, activeWorkspace(session, readBffConfig()).id);
    if (!upstream.ok) return await relayJson(upstream);
    return new Response(await upstream.arrayBuffer(), {
      headers: { "Content-Type": type, "Content-Disposition": `attachment; filename="${filename}"`, "Cache-Control": "no-store" },
    });
  } catch {
    return Response.json({ detail: "The file is unavailable right now." }, { status: 503 });
  }
}

/** Pass one uploaded file to the API unchanged. */
export async function forwardFile(path: string, file: File, unavailable: string): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const body = new FormData();
    body.set("file", file, file.name);
    return await relayJson(await apiFetch(path, token, activeWorkspace(session, config).id, { method: "POST", body }));
  } catch {
    return Response.json({ detail: unavailable }, { status: 503 });
  }
}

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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, agentsResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/agents", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(agentsResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !agentsResponse.ok) {
      return { state: "unavailable", workspaceName: ws.name };
    }
    return {
      state: "ready",
      workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      agents: (await agentsResponse.json()) as AgentCard[],
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export async function forwardJson(path: string, body: unknown, unavailable: string, method: "POST" | "PUT" = "POST"): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch(path, token, activeWorkspace(session, config).id, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return await relayJson(upstream);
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
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return null;
  try {
    const { token } = await auth0.getAccessToken();
    const response = await apiFetch(path, token, activeWorkspace(session, config).id);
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
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    const upstream = await apiFetch(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, token, activeWorkspace(session, config).id);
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, draftsResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/drafts?include_archived=true", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(draftsResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !draftsResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, profileResponse, paymentResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/business-profile", token, ws.id),
      apiFetch("/api/v1/payment-settings", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(profileResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !profileResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, listResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/workflows", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(listResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !listResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/purchases?include_archived=true", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/appointments?days=14", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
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
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const path = orderKey ? `/api/v1/invoices/${encodeURIComponent(orderKey)}` : "/api/v1/invoices";
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch(path, token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (viewResponse.status === 404) return { state: "not_found", workspaceName: ws.name };
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    const workspace = (await workspaceResponse.json()) as WorkspaceSession;
    if (orderKey) return { state: "ready", workspaceName: ws.name, workspace, list: null, invoice: (await viewResponse.json()) as InvoiceView, claims: [] };
    const claimsResponse = await apiFetch("/api/v1/payment-claims", token, ws.id);
    const claims = claimsResponse.ok ? ((await claimsResponse.json()) as { claims: PaymentClaim[] }).claims : [];
    return { state: "ready", workspaceName: ws.name, workspace, list: (await viewResponse.json()) as InvoiceList, invoice: null, claims };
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
export async function publicApiPost(path: string, body: unknown, accept = "application/json"): Promise<Response> {
  const config = readBffConfig();
  return fetch(new URL(path, config.apiBaseUrl), {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json", Accept: accept },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
}

/** Public reads by a key that is not secret (the website chat's settings). */
export async function publicApiGet(path: string): Promise<Response> {
  return fetch(new URL(path, readBffConfig().apiBaseUrl), { cache: "no-store", signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) });
}

export type PublicInvoiceLoad = { state: "ready"; invoice: PublicInvoice } | { state: "not_found" | "busy" | "unavailable" };

type LinkFailure = "not_found" | "busy" | "unavailable";

/** What a secret link's token opens, or why it does not. */
async function openLink(path: string, token: string): Promise<LinkFailure | { data: unknown }> {
  if (!hasCompleteBffConfiguration()) return "unavailable";
  try {
    const response = await publicApiPost(path, { token });
    if (response.ok) return { data: await response.json() };
    return response.status === 404 ? "not_found" : response.status === 429 ? "busy" : "unavailable";
  } catch {
    return "unavailable";
  }
}

export async function loadPublicInvoice(token: string): Promise<PublicInvoiceLoad> {
  const opened = await openLink("/api/v1/public/pay/invoice", token);
  return typeof opened === "string" ? { state: opened } : { state: "ready", invoice: opened.data as PublicInvoice };
}

export async function loadPublicQuotation(token: string): Promise<{ state: LinkFailure } | { state: "ready"; quote: PublicQuotation }> {
  const opened = await openLink("/api/v1/public/quotation", token);
  return typeof opened === "string" ? { state: opened } : { state: "ready", quote: opened.data as PublicQuotation };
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

// --- Workspaces: choose, create, join, and manage members ---------------------------

/** Calls that need a login but no workspace (listing, creating and joining workspaces). */
async function identityFetch(path: string, token: string, init?: RequestInit): Promise<Response> {
  const config = readBffConfig();
  return fetch(new URL(path, config.apiBaseUrl), {
    ...init,
    cache: "no-store",
    headers: { Accept: "application/json", Authorization: `Bearer ${token}`, ...init?.headers },
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
}

export type StartLoad =
  | { state: "configuration" | "signed_out" | "unavailable" }
  | { state: "ready"; workspaces: WorkspaceChoice[]; active: ActiveWorkspace; chosen: boolean; email: string };

export async function loadStart(): Promise<StartLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration" };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out" };
    const { token } = await auth0.getAccessToken();
    const response = await identityFetch("/api/v1/me/workspaces", token);
    if (!response.ok) return { state: "unavailable" };
    const { workspaces } = (await response.json()) as { workspaces: WorkspaceChoice[] };
    return {
      state: "ready",
      workspaces,
      active: activeWorkspace(session, config),
      chosen: Boolean(session.bizpilotWorkspace),
      email: typeof session.user.email === "string" ? session.user.email : "",
    };
  } catch {
    return { state: "unavailable" };
  }
}

/** Remember the workspace in the server-side session. The API still checks membership on every call. */
async function rememberWorkspace(workspaceId: string, token: string): Promise<Response> {
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  const response = await identityFetch("/api/v1/me/workspaces", token);
  if (!response.ok) return Response.json({ detail: "Workspaces unavailable." }, { status: 503 });
  const { workspaces } = (await response.json()) as { workspaces: WorkspaceChoice[] };
  const match = workspaces.find(workspace => workspace.workspace_id === workspaceId);
  if (!match) return Response.json({ detail: "You are not a member of that workspace." }, { status: 403 });
  await auth0.updateSession({ ...session, bizpilotWorkspace: { id: match.workspace_id, name: match.workspace_name } });
  return Response.json({ workspace_id: match.workspace_id, workspace_name: match.workspace_name }, { headers: { "Cache-Control": "no-store" } });
}

async function withToken(work: (token: string) => Promise<Response>, unavailable: string): Promise<Response> {
  const auth0 = getAuth0Client();
  if (!auth0 || !(await auth0.getSession())) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    return await work(token);
  } catch {
    return Response.json({ detail: unavailable }, { status: 503 });
  }
}

export function selectWorkspace(workspaceId: string): Promise<Response> {
  return withToken(token => rememberWorkspace(workspaceId, token), "Workspaces unavailable.");
}

/** Create or join, then switch to the resulting workspace. Errors pass through. */
async function joinThen(path: string, body: unknown, token: string): Promise<Response> {
  const upstream = await identityFetch(path, token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!upstream.ok) {
    return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  }
  const { workspace_id: workspaceId } = (await upstream.json()) as { workspace_id: string };
  return rememberWorkspace(workspaceId, token);
}

export function createWorkspace(name: string): Promise<Response> {
  return withToken(token => joinThen("/api/v1/workspaces", { name }, token), "Workspaces unavailable.");
}

export function acceptInvitation(inviteToken: string): Promise<Response> {
  return withToken(token => joinThen("/api/v1/invitations/accept", { token: inviteToken }, token), "Invitations unavailable.");
}

// --- Customer area (/my): a login with grants in shops, never a workspace member ---------

/** Whether a public link page can offer "Save to my account": null when sign-in is not set up. */
export async function customerSignedIn(): Promise<boolean | null> {
  if (!hasCompleteBffConfiguration()) return null;
  const auth0 = getAuth0Client();
  if (!auth0) return null;
  try {
    return Boolean(await auth0.getSession());
  } catch {
    return null;
  }
}

export type MyLoad =
  | { state: "configuration" | "signed_out" | "unavailable" }
  | { state: "ready"; email: string; shops: CustomerShop[]; hasWorkspace: boolean };

/** The shops this login can see as a customer, and whether it also works in a business. */
export async function loadMyShops(): Promise<MyLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration" };
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration" };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out" };
    const { token } = await auth0.getAccessToken();
    const [shops, workspaces] = await Promise.all([
      identityFetch("/api/v1/my/shops", token),
      identityFetch("/api/v1/me/workspaces", token),
    ]);
    if (!shops.ok) return { state: "unavailable" };
    const listed = workspaces.ok ? ((await workspaces.json()) as { workspaces?: unknown[] }).workspaces ?? [] : [];
    return {
      state: "ready",
      email: typeof session.user.email === "string" ? session.user.email : "",
      shops: ((await shops.json()) as { shops: CustomerShop[] }).shops,
      hasWorkspace: listed.length > 0,
    };
  } catch {
    return { state: "unavailable" };
  }
}

export type MyShopLoad =
  | { state: "configuration" | "signed_out" | "unavailable" | "not_found" }
  | { state: "ready"; view: CustomerShopView };

/** What this login may see in one shop. "not_found" also covers a shop that is not theirs. */
export async function loadMyShop(shopId: string): Promise<MyShopLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration" };
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration" };
  try {
    if (!(await auth0.getSession())) return { state: "signed_out" };
    const { token } = await auth0.getAccessToken();
    const response = await identityFetch(`/api/v1/my/shops/${encodeURIComponent(shopId)}`, token);
    if (response.status === 404) return { state: "not_found" };
    if (!response.ok) return { state: "unavailable" };
    return { state: "ready", view: (await response.json()) as CustomerShopView };
  } catch {
    return { state: "unavailable" };
  }
}

/** Save a quotation, pay or invitation link to the signed-in customer's account. */
export function linkCustomer(kind: LinkKind, linkToken: string): Promise<Response> {
  return withToken(async token => relayJson(await identityFetch("/api/v1/my/links", token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, token: linkToken }),
  })), "Your account is unavailable right now.");
}

export type MyDocumentLoad<T> =
  | { state: "configuration" | "signed_out" | "unavailable" | "not_found" }
  | { state: "ready"; document: T };

/** One quotation or bill the customer may open; "not_found" also covers no live link from the shop. */
export async function loadMyDocument<T>(shopId: string, kind: "quotations" | "invoices", key: string): Promise<MyDocumentLoad<T>> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration" };
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration" };
  try {
    if (!(await auth0.getSession())) return { state: "signed_out" };
    const { token } = await auth0.getAccessToken();
    const response = await identityFetch(`/api/v1/my/shops/${encodeURIComponent(shopId)}/${kind}/${encodeURIComponent(key)}`, token);
    if (response.status === 404) return { state: "not_found" };
    if (!response.ok) return { state: "unavailable" };
    return { state: "ready", document: (await response.json()) as T };
  } catch {
    return { state: "unavailable" };
  }
}

/** A read in the customer area (e.g. the shop chat's history), as the signed-in customer. */
export function forwardMyGet(path: string): Promise<Response> {
  return withToken(async token => relayJson(await identityFetch(path, token)), "Your account is unavailable right now.");
}

/** Accept a quotation, or report a payment, as the signed-in customer. */
export function forwardMyDocument(path: string, body?: unknown, accept = "application/json"): Promise<Response> {
  return withToken(async token => relayJson(await identityFetch(path, token, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json", Accept: accept },
    body: body === undefined ? undefined : JSON.stringify(body),
  })), "Your account is unavailable right now.");
}

export type MembersLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; view: MembersView };

export async function loadMembersWorkspace(): Promise<MembersLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, viewResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/members", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status) || [401, 403].includes(viewResponse.status)) {
      return { state: "denied", workspaceName: ws.name };
    }
    if (!workspaceResponse.ok || !viewResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      view: (await viewResponse.json()) as MembersView,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export function forwardInvite(body: { email: string; role: Role }): Promise<Response> {
  return forwardJson("/api/v1/invitations", body, "Invitations unavailable.");
}

/** The shop's view of who can open a customer or lead in the customer portal. */
export async function forwardPortalAccess(query: string): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  try {
    const { token } = await auth0.getAccessToken();
    return await relayJson(await apiFetch(`/api/v1/customer-portal?${query}`, token, activeWorkspace(session, config).id));
  } catch {
    return Response.json({ detail: "Customer portal unavailable." }, { status: 503 });
  }
}

export function forwardPortalInvite(body: unknown): Promise<Response> {
  return forwardJson("/api/v1/customer-portal/invitations", body, "Customer portal unavailable.");
}

export function forwardPortalRevoke(kind: "invitations" | "links", id: string): Promise<Response> {
  return forwardJson(`/api/v1/customer-portal/${kind}/${encodeURIComponent(id)}/revoke`, undefined, "Customer portal unavailable.");
}

export function forwardInviteRevoke(invitationId: string): Promise<Response> {
  return forwardJson(`/api/v1/invitations/${encodeURIComponent(invitationId)}/revoke`, undefined, "Invitations unavailable.");
}

export function forwardMemberRole(membershipId: string, role: Role): Promise<Response> {
  return forwardJson(`/api/v1/members/${encodeURIComponent(membershipId)}/role`, { role }, "Members unavailable.", "PUT");
}

export function forwardMemberRevoke(membershipId: string): Promise<Response> {
  return forwardJson(`/api/v1/members/${encodeURIComponent(membershipId)}/revoke`, undefined, "Members unavailable.");
}

export function forwardEmployeeLogin(employeeKey: string, membershipId: string | null): Promise<Response> {
  return forwardJson(`/api/v1/employees/${encodeURIComponent(employeeKey)}/login`, { membership_id: membershipId }, "Members unavailable.", "PUT");
}

export interface DashboardData {
  inventory: Section<InventoryItem[]>;
  invoices: Section<InvoiceList>;
  proposals: Section<AgentProposal[]>;
  appointments: Section<AppointmentsView>;
  drafts: Section<Draft[]>;
  workflows: Section<WorkflowList>;
  inbox: Section<InboxView>;
  followUps: Section<NextActionList>;
}

export type DashboardLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; data: DashboardData };

async function section<T>(request: Promise<Response>, read: (body: unknown) => T): Promise<Section<T>> {
  try {
    const response = await request;
    if (response.status === 401 || response.status === 403) return { status: "denied" };
    if (!response.ok) return { status: "unavailable" };
    return { status: "ready", data: read(await response.json()) };
  } catch {
    return { status: "unavailable" };
  }
}

/** Today's overview: each card loads on its own, so one slow or forbidden API never blanks the page. */
export async function loadDashboard(): Promise<DashboardLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const get = (path: string) => apiFetch(path, token, ws.id);
    const [workspaceResponse, inventory, invoices, proposals, appointments, drafts, workflows, inbox, followUps] = await Promise.all([
      get("/api/v1/workspace"),
      section(fetchAllInventory(get), body => {
        const page = body as ApiInventoryPage;
        if (page.next_cursor) throw new Error("Inventory is incomplete"); // no card is better than wrong counts
        return page.items.map(merchantInventoryItem);
      }),
      section(get("/api/v1/invoices"), body => body as InvoiceList),
      section(get("/api/v1/proposals"), body => (body as { proposals: AgentProposal[] }).proposals),
      section(get("/api/v1/appointments?days=14"), body => body as AppointmentsView),
      section(get("/api/v1/drafts"), body => (body as { drafts: Draft[] }).drafts),
      section(get("/api/v1/workflows"), body => body as WorkflowList),
      section(get("/api/v1/inbox"), body => body as InboxView),
      section(get("/api/v1/next-actions"), body => body as NextActionList),
    ]);
    if ([401, 403].includes(workspaceResponse.status)) return { state: "denied", workspaceName: ws.name };
    if (!workspaceResponse.ok) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      data: { inventory, invoices, proposals, appointments, drafts, workflows, inbox, followUps },
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

/** Only the number, for the sidebar badge; a role without the inbox gets the API's refusal. */
export async function forwardInboxCount(): Promise<Response> {
  const view = await getJson<InboxView>("/api/v1/inbox");
  const init = { headers: { "Cache-Control": "no-store" } };
  return view ? Response.json({ open_count: view.open_count }, init) : Response.json({ detail: "Inbox unavailable." }, { ...init, status: 503 });
}

/** Pending proposals plus the action types this member may approve, for the drawer and the approvals badge. */
export async function forwardPendingApprovals(): Promise<Response> {
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  const session = auth0 ? await auth0.getSession() : null;
  if (!auth0 || !session) return Response.json({ detail: "Authentication required." }, { status: 401 });
  const headers = { "Cache-Control": "no-store" };
  try {
    const { token } = await auth0.getAccessToken();
    const ws = activeWorkspace(session, config);
    const [workspace, proposals] = await Promise.all([apiFetch("/api/v1/workspace", token, ws.id), apiFetch("/api/v1/proposals", token, ws.id)]);
    if (!workspace.ok) return Response.json({ detail: "Workspace unavailable." }, { status: workspace.status === 403 ? 403 : 503, headers });
    const access = (await workspace.json()) as WorkspaceSession;
    const list = proposals.ok ? ((await proposals.json()) as { proposals: AgentProposal[] }).proposals : [];
    return Response.json({
      proposals: list.filter(item => item.status === "pending"),
      approvable: approvableActions(access.permissions),
      visible: proposals.ok,
    }, { headers });
  } catch {
    return Response.json({ detail: "Approvals unavailable." }, { status: 503, headers });
  }
}

export type ApprovalsLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; proposals: AgentProposal[]; visible: boolean };

/** Pending proposals for the Approvals page. A role that cannot list proposals still gets the page, with a note. */
export async function loadApprovals(): Promise<ApprovalsLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, proposalsResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch("/api/v1/proposals", token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status)) return { state: "denied", workspaceName: ws.name };
    if (!workspaceResponse.ok || (!proposalsResponse.ok && proposalsResponse.status !== 403)) return { state: "unavailable", workspaceName: ws.name };
    const proposals = proposalsResponse.ok ? ((await proposalsResponse.json()) as { proposals: AgentProposal[] }).proposals : [];
    return {
      state: "ready",
      workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      proposals: proposals.filter(item => item.status === "pending"),
      visible: proposalsResponse.ok,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

export type AuditLoad =
  | { state: "configuration" | "signed_out" | "denied" | "unavailable"; workspaceName: string }
  | { state: "ready"; workspaceName: string; workspace: WorkspaceSession; page: AuditPage | null };

/** One page of the activity timeline. A role without audit access still gets the page, with a note. */
export async function loadAudit(before: string | null): Promise<AuditLoad> {
  if (!hasCompleteBffConfiguration()) return { state: "configuration", workspaceName: "Merchant workspace" };
  const config = readBffConfig();
  const auth0 = getAuth0Client();
  if (!auth0) return { state: "configuration", workspaceName: config.workspaceName };
  try {
    const session = await auth0.getSession();
    if (!session) return { state: "signed_out", workspaceName: config.workspaceName };
    const ws = activeWorkspace(session, config);
    const { token } = await auth0.getAccessToken();
    const [workspaceResponse, auditResponse] = await Promise.all([
      apiFetch("/api/v1/workspace", token, ws.id),
      apiFetch(`/api/v1/audit${before ? `?before=${encodeURIComponent(before)}` : ""}`, token, ws.id),
    ]);
    if ([401, 403].includes(workspaceResponse.status)) return { state: "denied", workspaceName: ws.name };
    if (!workspaceResponse.ok || (!auditResponse.ok && auditResponse.status !== 403)) return { state: "unavailable", workspaceName: ws.name };
    return {
      state: "ready",
      workspaceName: ws.name,
      workspace: (await workspaceResponse.json()) as WorkspaceSession,
      page: auditResponse.ok ? ((await auditResponse.json()) as AuditPage) : null,
    };
  } catch {
    return { state: "unavailable", workspaceName: config.workspaceName };
  }
}

/** True when a merchant session exists; used only to send signed-in visitors from / to their dashboard. */
export async function hasMerchantSession(): Promise<boolean> {
  if (!hasCompleteBffConfiguration()) return false;
  const auth0 = getAuth0Client();
  if (!auth0) return false;
  try { return Boolean(await auth0.getSession()); } catch { return false; }
}
