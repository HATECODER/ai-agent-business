import { NextRequest, NextResponse } from "next/server";

import { getAuth0Client } from "@/lib/auth0";
import { hasCompleteBffConfiguration, readAuth0Config, readBffConfig } from "@/lib/bff-config";
import { TURNSTILE_ORIGIN, frameAncestors, widgetKeyFromPath } from "@/lib/widget";

/** Which websites may show this shop's chat in a frame. Anything unexpected means none. */
async function widgetAncestors(key: string): Promise<string> {
  if (!hasCompleteBffConfiguration()) return "'none'";
  try {
    const response = await fetch(new URL(`/api/v1/public/widget/${key}`, readBffConfig().apiBaseUrl), { cache: "no-store", signal: AbortSignal.timeout(20_000) });
    return response.ok ? frameAncestors(await response.json()) : "'none'";
  } catch {
    return "'none'";
  }
}

function contentSecurityPolicy(nonce: string, ancestors = "'none'"): string {
  const development = process.env.NODE_ENV !== "production";
  const authDomain = hasCompleteBffConfiguration() ? `https://${readAuth0Config().domain}` : "";
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${development ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' 'nonce-${nonce}'`,
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self'${development ? " ws: http:" : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    `form-action 'self' ${authDomain}`.trim(),
    `frame-ancestors ${ancestors}`,
    ...(ancestors === "'none'" ? [] : [`frame-src ${TURNSTILE_ORIGIN}`]),
    "upgrade-insecure-requests",
  ].join("; ");
}

export async function proxy(request: NextRequest): Promise<NextResponse> {
  if (request.nextUrl.pathname.startsWith("/auth/") && hasCompleteBffConfiguration()) {
    return (await getAuth0Client()!.middleware(request)) as NextResponse;
  }

  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const widgetKey = widgetKeyFromPath(request.nextUrl.pathname);
  const policy = contentSecurityPolicy(nonce, widgetKey ? await widgetAncestors(widgetKey) : undefined);
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|sitemap.xml|robots.txt).*)"],
};
