/** Browser calls to this site's own /api/bff routes, with one failure shape for every form. */
export interface SendResult { ok: boolean; payload: Record<string, unknown>; }

export async function send(path: string, method: "POST" | "PUT", body?: unknown): Promise<SendResult> {
  const upload = body instanceof FormData;
  try {
    const response = await fetch(path, {
      method, credentials: "same-origin",
      headers: body === undefined || upload ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : upload ? body : JSON.stringify(body),
    });
    const payload = response.status === 204 ? {} : ((await response.json()) as Record<string, unknown>);
    return { ok: response.ok, payload };
  } catch {
    return { ok: false, payload: { detail: "Could not reach BizPilot. Try again." } };
  }
}

export function detail(payload: Record<string, unknown>, fallback: string): string {
  return typeof payload.detail === "string" ? payload.detail : fallback;
}
