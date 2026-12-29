/** How the BFF passes API responses on. Pure, so it is tested without a session. */

/** Statuses that must not carry a body: `new Response` throws when given even an empty one. */
const NO_BODY = new Set([204, 205, 304]);

export async function relayJson(upstream: Response): Promise<Response> {
  // A chat reply sent word by word: pass each word on as it comes. no-transform also keeps Next from
  // compressing it, which would hold the words back.
  if (upstream.body && upstream.headers.get("content-type")?.startsWith("text/event-stream")) {
    return new Response(upstream.body, {
      status: upstream.status,
      headers: { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no" },
    });
  }
  return new Response(NO_BODY.has(upstream.status) ? null : await upstream.arrayBuffer(), {
    status: upstream.status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

interface Page { items: unknown[]; next_cursor: string | null; limit: number }

/** The API's own ceiling for a complete read: 100 pages of 100 rows. */
export const MAX_INVENTORY_PAGES = 100;

/**
 * Every inventory page as one response, so counts cover the whole stock list. A failed page is
 * returned as is. `next_cursor` stays set only when the ceiling was reached and rows are missing.
 */
export async function fetchAllInventory(get: (path: string) => Promise<Response>, maxPages = MAX_INVENTORY_PAGES): Promise<Response> {
  const items: unknown[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < maxPages; page += 1) {
    const response = await get(`/api/v1/inventory?limit=100${cursor ? `&after=${encodeURIComponent(cursor)}` : ""}`);
    if (!response.ok) return response;
    const body = (await response.json()) as Page;
    items.push(...body.items);
    cursor = body.next_cursor;
    if (!cursor) break;
  }
  return Response.json({ items, next_cursor: cursor, limit: 100 });
}
