import { expect, test } from "@playwright/test";

test.use({ storageState: { cookies: [], origins: [] } });

test("inventory fails closed without a managed session", async ({ page }) => {
  const response = await page.goto("/inventory");
  expect(response?.status()).toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: "Inventory", exact: true })).toBeVisible();
  await expect(page.getByText("Secure merchant session required")).toBeVisible();
  await expect(page.getByText("Classic Oxford Shirt")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /preview/i })).toBeDisabled();
});

test("mobile inventory shell has no page-level horizontal overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/inventory");
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    page: document.documentElement.scrollWidth,
  }));
  expect(dimensions.page).toBeLessThanOrEqual(dimensions.viewport);
  await expect(page.getByText("Live CSV preview is not enabled")).toBeVisible();
  await expect(page.getByRole("button", { name: "Preview unavailable" })).toBeDisabled();
});

test("application responses carry the browser security policy", async ({ page }) => {
  const response = await page.goto("/inventory");
  const headers = response?.headers() ?? {};
  expect(headers["content-security-policy"]).toContain("script-src 'self' 'nonce-");
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["x-frame-options"]).toBe("DENY");
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["permissions-policy"]).toContain("camera=()");
  expect(headers["x-powered-by"]).toBeUndefined();
});

test("browser storage contains no bearer or identity token", async ({ page, context }) => {
  await page.goto("/inventory");
  const storage = await page.evaluate(() => ({
    local: Object.entries(localStorage),
    session: Object.entries(sessionStorage),
    visibleCookie: document.cookie,
  }));
  expect(JSON.stringify(storage)).not.toMatch(/access[_-]?token|id[_-]?token|bearer/iu);
  const cookies = await context.cookies();
  expect(cookies.filter((cookie) => !cookie.httpOnly).map((cookie) => cookie.name).join(" ")).not.toMatch(/session|auth|token/iu);
});

test("client access-token route is unavailable", async ({ request }) => {
  const response = await request.get("/auth/access-token", { maxRedirects: 0 });
  expect(response.status()).not.toBe(200);
  expect(await response.text()).not.toMatch(/"token"\s*:/u);
});

test("cross-origin preview mutation is never accepted", async ({ request }) => {
  const response = await request.post("/api/bff/inventory/imports/preview", {
    headers: { Origin: "https://attacker.invalid", "Content-Type": "multipart/form-data; boundary=empty" },
    data: "--empty--",
  });
  expect([403, 503]).toContain(response.status());
  expect(await response.json()).toEqual(
    response.status() === 403
      ? { detail: "Request origin denied." }
      : { detail: "Merchant session is not configured." },
  );
});

test("cross-origin workspace and member mutations are never accepted", async ({ request }) => {
  for (const path of ["/api/bff/workspaces", "/api/bff/workspaces/select", "/api/bff/invitations", "/api/bff/invitations/accept"]) {
    const response = await request.post(path, {
      headers: { Origin: "https://attacker.invalid", "Content-Type": "application/json" },
      data: { name: "Forged Shop", workspace_id: "00000000-0000-4000-8000-000000000000", email: "a@b.example", role: "owner", token: "A".repeat(22) },
    });
    expect([403, 503]).toContain(response.status());
  }
});

test("invitation pages are not indexed and leak no referrer", async ({ page }) => {
  const response = await page.goto("/join/abcDEF123_-abcDEF123_-");
  expect(response?.status()).toBeLessThan(500);
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/u);
  await expect(page.locator('meta[name="referrer"]')).toHaveAttribute("content", "no-referrer");
});

test("the customer area never offers business creation and is not indexed", async ({ page }) => {
  for (const path of ["/my", "/my/6f1c1c1e-2b9e-4b8a-9a5b-0c1d2e3f4a5b", "/my/join/abcDEF123_-abcDEF123_-"]) {
    const response = await page.goto(path);
    expect(response?.status(), path).toBeLessThan(500);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/u);
    await expect(page.getByText("Create your business")).toHaveCount(0);
  }
  await expect(page.locator('meta[name="referrer"]')).toHaveAttribute("content", "no-referrer");
});

test("cross-origin customer link requests are never accepted", async ({ request }) => {
  const response = await request.post("/api/my/links", {
    headers: { Origin: "https://attacker.invalid", "Content-Type": "application/json" },
    data: { kind: "invite", token: "A".repeat(22) },
  });
  expect([403, 503]).toContain(response.status());
});

test("cross-origin customer-portal changes are never accepted", async ({ request }) => {
  const id = "00000000-0000-4000-8000-000000000000";
  for (const path of ["/api/bff/customer-portal/invitations", `/api/bff/customer-portal/links/${id}/revoke`, `/api/bff/customer-portal/invitations/${id}/revoke`]) {
    const response = await request.post(path, {
      headers: { Origin: "https://attacker.invalid", "Content-Type": "application/json" },
      data: { customer_key: "CUST-001" },
    });
    expect([403, 503], path).toContain(response.status());
  }
  expect([401, 404, 503]).toContain((await request.get("/api/bff/customer-portal?customer_key=CUST-001")).status());
});

test("cross-origin customer accepts and payment reports are never accepted", async ({ request }) => {
  const shop = "6f1c1c1e-2b9e-4b8a-9a5b-0c1d2e3f4a5b";
  for (const path of [`/api/my/shops/${shop}/quotations/QT-0001/accept`, `/api/my/shops/${shop}/invoices/ORD-1/claim`]) {
    const response = await request.post(path, {
      headers: { Origin: "https://attacker.invalid", "Content-Type": "application/json" },
      data: { method: "cod" },
    });
    expect([403, 503], path).toContain(response.status());
  }
});

test("cross-origin customer chat requests are never accepted", async ({ request }) => {
  const shop = "6f1c1c1e-2b9e-4b8a-9a5b-0c1d2e3f4a5b";
  for (const action of ["start", "message", "messages"]) {
    const response = await request.post(`/api/my/shops/${shop}/chat/${action}`, {
      headers: { Origin: "https://attacker.invalid", "Content-Type": "application/json" },
      data: { token: "A".repeat(22), message: "hi" },
    });
    expect([403, 503], action).toContain(response.status());
  }
});
