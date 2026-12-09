import { existsSync } from "node:fs";
import { resolve } from "node:path";

import { expect, test, type Page } from "@playwright/test";

const authState = resolve("playwright/.auth/merchant.json");
test.skip(!existsSync(authState), "Capture a staging merchant session first with npm run browser:auth:capture.");
test.use({ storageState: authState, video: "on" });
test.setTimeout(120_000);

// The Assistant answers with AI, so wording varies: check the record IDs that come from SQL.
async function ask(page: Page, question: string, expectedText: RegExp) {
  const before = await page.locator(".answer-text").count();
  await page.getByLabel("Message").fill(question);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const answer = page.locator(".answer-text").nth(before);
  await expect(answer).toContainText(expectedText, { timeout: 45_000 });
  return answer;
}

async function runWalkthrough(page: Page) {
  await page.goto("/inventory");
  await expect(page.getByRole("heading", { name: "Inventory", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign out" })).toBeVisible();
  await expect(page.getByText("Secure merchant session required")).toHaveCount(0);

  const summary = page.getByRole("region", { name: "Inventory summary" });
  await expect(summary).toContainText(/Variants\s*12/u);
  await expect(summary).toContainText(/Low stock\s*5/u);
  await expect(summary).toContainText(/Out of stock\s*2/u);

  const search = page.getByPlaceholder("Search inventory");
  await search.fill("BP-KUR-BLU-M");
  await expect(page.getByRole("cell", { name: "BP-KUR-BLU-M", exact: true })).toBeVisible();
  await expect(page.getByRole("row")).toHaveCount(2);
  await search.fill("");
  await page.getByLabel("Needs attention").check();
  const stockRows = page.locator("tbody");
  await expect(stockRows.getByText("Low stock", { exact: true })).toHaveCount(5);
  await expect(stockRows.getByText("Out of stock", { exact: true })).toHaveCount(2);
  await page.getByLabel("Needs attention").uncheck();

  // Staging runs BIZPILOT_IMPORT_MODE=validated: the upload is on, and stock changes only after approval.
  await expect(page.getByText("Live CSV preview is not enabled")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Preview CSV" })).toBeDisabled();
  await expect(page.getByText("Stock changes only after an owner or manager approves")).toBeVisible();

  await page.getByRole("link", { name: "Assistant", exact: true }).click();
  await expect(page.getByRole("heading", { name: /BizPilot Assistant/u })).toBeVisible();
  await expect(page.getByText("Deterministic demo mode")).toHaveCount(0);

  await ask(page, "What tasks need attention?", /TASK-00[1-4]/iu);
  await expect(page.getByText(/Answered by/u).last()).toBeVisible();
  await ask(page, "Which products need restocking?", /BP-[A-Z]{3}-/u);
  await expect(page.getByRole("button", { name: /execute|purchase/iu })).toHaveCount(0);
}

test("clean-browser walkthrough 1", async ({ page }) => {
  await runWalkthrough(page);
});

test("clean-browser walkthrough 2", async ({ page }) => {
  await runWalkthrough(page);
});

for (const device of [
  { name: "phone", width: 390, height: 844 },
  { name: "tablet", width: 820, height: 1180 },
  { name: "desktop", width: 1440, height: 900 },
]) {
  test(`inventory shell fits ${device.name}`, async ({ page }) => {
    await page.setViewportSize({ width: device.width, height: device.height });
    await page.goto("/inventory");
    await expect(page.getByRole("heading", { name: "Inventory", exact: true })).toBeVisible();
    const sizing = await page.evaluate(() => ({
      body: document.body.scrollWidth,
      viewport: document.documentElement.clientWidth,
    }));
    expect(sizing.body).toBeLessThanOrEqual(sizing.viewport);
    await expect(page.getByRole("navigation").getByRole("link", { name: "Assistant", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Preview CSV" })).toBeVisible();
  });
}
