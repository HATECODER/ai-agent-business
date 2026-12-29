/** Website chat: shared types, request checks and the frame rule. Pure, so it is unit-tested. */

export const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";
export const WIDGET_KEY_PATTERN = /^[A-Za-z0-9_-]{22}$/;
export const MAX_CHAT_CHARS = 1000;
// The same shape the API accepts; checked again because it goes into a response header.
const ORIGIN = /^(https:\/\/[a-z0-9.-]{3,190}|http:\/\/localhost)(:\d{2,5})?$/;

export interface WidgetConfig { shop_name: string; greeting_en: string; greeting_bn: string; allowed_origins: string[]; whatsapp: string | null; }
export interface ChatMessage { position: number; role: "customer" | "agent" | "owner"; body: string; }
export interface ChatReply { status: "answered" | "waiting" | "closed" | "expired"; reply: string; position: number | null; waiting: boolean; }
export interface MessageList { messages: ChatMessage[]; waiting: boolean; }
export type ChatLine = Pick<ChatMessage, "role" | "body"> & { position: number | null };

/** Add messages read from the server, once each and in order. Lines shown before they were read are replaced. */
export function mergeLines(lines: ChatLine[], fresh: ChatMessage[]): ChatLine[] {
  const known = new Set(lines.map(line => line.position));
  const added = fresh.filter(message => !known.has(message.position));
  if (added.length === 0) return lines;
  return [...lines.filter(line => line.position !== null), ...added].sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
}

export interface WidgetSettings {
  enabled: boolean; allowed_origins: string[]; greeting_en: string; greeting_bn: string; daily_message_cap: number;
  record_version: number; public_key: string | null; messages_today: number; ready: boolean;
}
export type WidgetSettingsBody = Pick<WidgetSettings, "enabled" | "allowed_origins" | "greeting_en" | "greeting_bn" | "daily_message_cap" | "record_version">;

export function widgetKeyFromPath(pathname: string): string | null {
  const key = pathname.match(/^\/w\/([^/]+)\/?$/u)?.[1] ?? "";
  return WIDGET_KEY_PATTERN.test(key) ? key : null;
}

/** The CSP frame-ancestors value for a shop's chat; 'none' unless every origin is well formed. */
export function frameAncestors(config: unknown): string {
  const origins = (config as { allowed_origins?: unknown } | null)?.allowed_origins;
  const usable = Array.isArray(origins) && origins.length > 0 && origins.length <= 5 && origins.every(o => typeof o === "string" && ORIGIN.test(o));
  return usable ? origins.join(" ") : "'none'";
}

/** The page the chat is shown on: the browser's own record first, then what widget.js passed. */
export function hostOrigin(ancestor: string | undefined, passed: string | null): string {
  const value = (ancestor ?? passed ?? "").toLowerCase();
  return ORIGIN.test(value) ? value : "";
}

/** Check a browser request and return the API path and body for it, or null. */
export function widgetCall(action: string, body: Record<string, unknown>): { path: string; body: Record<string, unknown> } | null {
  const text = (value: unknown, limit: number): value is string => typeof value === "string" && value.trim().length > 0 && value.length <= limit;
  if (action === "session") {
    if (!text(body.key, 22) || !WIDGET_KEY_PATTERN.test(body.key) || !text(body.origin, 200) || !ORIGIN.test(body.origin) || !text(body.turnstile_token, 2048)) return null;
    return { path: `/api/v1/public/widget/${body.key}/session`, body: { origin: body.origin, turnstile_token: body.turnstile_token } };
  }
  if (!text(body.token, 22) || !WIDGET_KEY_PATTERN.test(body.token)) return null;
  if (action === "message") return text(body.message, MAX_CHAT_CHARS) ? { path: "/api/v1/public/widget/session/message", body: { token: body.token, message: body.message } } : null;
  if (action === "messages") {
    const after = body.after ?? 0;
    return typeof after === "number" && Number.isInteger(after) && after >= 0 ? { path: "/api/v1/public/widget/session/messages", body: { token: body.token, after } } : null;
  }
  return null;
}

/** The first address in X-Forwarded-For: good enough to slow a flood, never used for access. */
export function visitorAddress(forwarded: string | null): string {
  return (forwarded ?? "").split(",")[0].trim().slice(0, 64);
}

export function parseWidgetSettings(body: Record<string, unknown>): WidgetSettingsBody | null {
  const { enabled, allowed_origins: origins, greeting_en: en, greeting_bn: bn, daily_message_cap: cap, record_version: version } = body;
  if (typeof enabled !== "boolean" || typeof en !== "string" || typeof bn !== "string" || en.length > 200 || bn.length > 200) return null;
  if (!Array.isArray(origins) || origins.length > 5 || !origins.every(o => typeof o === "string" && o.length <= 200)) return null;
  if (!Number.isInteger(cap) || !Number.isInteger(version)) return null;
  return { enabled, allowed_origins: origins, greeting_en: en, greeting_bn: bn, daily_message_cap: cap as number, record_version: version as number };
}

/** The address of a shop's own chat page on BizPilot, to share on Facebook, WhatsApp or anywhere. */
export const chatLink = (appUrl: string, key: string): string => `${appUrl}/w/${key}`;

/** Split the saved addresses into "BizPilot's own chat page is on" and the shop's websites. */
export function splitOrigins(origins: string[], appUrl: string): { hosted: boolean; websites: string[] } {
  const own = appUrl.toLowerCase();
  return { hosted: own !== "" && origins.includes(own), websites: origins.filter(origin => origin !== own) };
}

export const embedSnippet = (appUrl: string, key: string): string =>
  `<script src="${appUrl}/widget.js" data-bizpilot-key="${key}" async></script>`;
