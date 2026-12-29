/** Read a chat reply that arrives word by word (server-sent events) or all at once (JSON). */

export const REPLY_TYPES = "text/event-stream, application/json";
const LOST = "The connection was lost. If no answer appears, send it again. · উত্তর না এলে আবার পাঠান।";

/** One event as (name, data), or null for a comment or anything malformed. */
export function parseEvent(block: string): { name: string; data: Record<string, unknown> } | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split(/\r?\n/u)) {
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  try {
    const value: unknown = JSON.parse(data.join("\n"));
    return value && typeof value === "object" && !Array.isArray(value) ? { name, data: value as Record<string, unknown> } : null;
  } catch { return null; }
}

/** The reply's status and body. `onText` gets the text so far each time a word arrives. */
export async function readReply<T>(response: Response, onText: (text: string) => void): Promise<{ status: number; payload: T & { detail?: string } }> {
  type Payload = T & { detail?: string };
  if (!response.headers.get("content-type")?.startsWith("text/event-stream") || !response.body) {
    return { status: response.status, payload: await response.json() as Payload };
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder(); // keeps a Bangla letter whole when it is split over two chunks
  let buffer = "", text = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/u);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const event = parseEvent(block);
        if (event?.name === "word" && typeof event.data.text === "string") { text += event.data.text; onText(text); }
        if (event?.name === "done") return { status: 200, payload: event.data as Payload };
        if (event?.name === "error") return { status: 503, payload: event.data as Payload };
      }
      if (done) break;
    }
  } catch { /* cut off: the server has stored what it wrote */ }
  return { status: 0, payload: { detail: LOST } as Payload };
}
