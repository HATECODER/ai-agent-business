import { expect, test } from "@playwright/test";

test("signed-out visitors get the landing page with sign-up and sign-in", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Your shop’s AI team.");
  const start = page.getByRole("link", { name: "Get started" }).first();
  await expect(start).toHaveAttribute("href", /\/auth\/login\?screen_hint=signup/);
  await expect(page.getByRole("link", { name: "Sign in" }).first()).toHaveAttribute("href", /\/auth\/login/);
  await expect(page.getByRole("link", { name: "Create a customer account" })).toHaveAttribute("href", "/auth/login?screen_hint=signup&returnTo=/my");
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /^index, follow$/);
  const overflow = await page.evaluate(() => document.body.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("the language switch renders the page in Bangla and remembers it", async ({ page, context }) => {
  await page.goto("/");
  await page.getByRole("group", { name: "Language" }).getByRole("button", { name: "বাংলা" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("আপনার দোকানের এআই টিম।");
  await expect(page.locator(".landing")).toHaveAttribute("lang", "bn");
  expect((await context.cookies()).find(cookie => cookie.name === "bp_lang")?.value).toBe("bn");
  await page.reload();
  await expect(page.getByRole("group", { name: "ভাষা" }).getByRole("button", { name: "বাংলা" })).toHaveAttribute("aria-pressed", "true");
});

test("search engines may index only the landing page", async ({ page, request }) => {
  const robots = await (await request.get("/robots.txt")).text();
  for (const path of ["/dashboard", "/pay/", "/join/", "/api/"]) expect(robots).toContain(`Disallow: ${path}`);
  await page.goto("/inventory");
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
});
