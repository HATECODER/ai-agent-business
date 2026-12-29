import { NextRequest } from "next/server";

import { forwardMyDocument } from "@/lib/bff";
import { guardedJson } from "@/lib/bff-guard";
import { REPLY_TYPES } from "@/lib/chat-stream";
import { CHAT_ACTIONS, isShopId } from "@/lib/customer-area";
import { MAX_CHAT_CHARS } from "@/lib/widget";

export const runtime = "nodejs";

const TOKEN = /^[A-Za-z0-9_-]{22}$/;

/** Start a chat with the shop, send a message, or read new replies, as the signed-in customer. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ shopId: string; action: string }> }): Promise<Response> {
  const checked = await guardedJson(request, true);
  if (checked instanceof Response) return checked;
  const { shopId, action } = await params;
  if (!isShopId(shopId) || !(CHAT_ACTIONS as readonly string[]).includes(action)) return Response.json({ detail: "Not found." }, { status: 404 });
  const path = `/api/v1/my/shops/${shopId}/chat/${action}`;
  if (action === "start") return forwardMyDocument(path);
  const { token, message, after } = checked.body;
  if (typeof token !== "string" || !TOKEN.test(token)) return Response.json({ detail: "This chat has ended. Start a new one." }, { status: 404 });
  if (action === "message") {
    if (typeof message !== "string" || !message.trim() || message.length > MAX_CHAT_CHARS) return Response.json({ detail: "Write a message first." }, { status: 422 });
    return forwardMyDocument(path, { token, message }, REPLY_TYPES);
  }
  const position = typeof after === "number" && Number.isInteger(after) && after >= 0 && after <= 100_000 ? after : 0;
  return forwardMyDocument(path, { token, after: position });
}
