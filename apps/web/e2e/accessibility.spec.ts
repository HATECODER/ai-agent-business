import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// WCAG 2.1 AA checks on pages that render without a signed-in session, in both themes.
const PAGES = ["/", "/dashboard", "/approvals", "/audit", "/inventory", "/leads", "/quotations", "/quotations/new", "/inbox", "/inbox/HT-0A1B2C3D", "/settings/widget", "/agents", "/copilot", "/workflows", "/start", "/join/abcDEF123_-abcDEF123_-", "/my", "/my/join/abcDEF123_-abcDEF123_-"];

for (const theme of ["light", "dark"]) {
  for (const path of PAGES) {
    test(`${path} has no accessibility violations (${theme})`, async ({ page, context, baseURL }) => {
      await context.addCookies([{ name: "bp_theme", value: theme, url: baseURL ?? "http://localhost:3000" }]);
      await page.emulateMedia({ reducedMotion: "reduce" }); // check the settled page, not mid-animation
      await page.goto(path);
      await page.waitForTimeout(450); // let entrance animations finish before contrast checks
      const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const summary = results.violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(" ")).slice(0, 3).join(", ")}`);
      expect(summary).toEqual([]);
    });
  }
}
