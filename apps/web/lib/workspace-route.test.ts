import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

import { MERCHANT_PAGES, isMerchantPage, needsWorkspaceChoice, safeNext, startPath } from "./workspace-route.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("business pages are recognised, public and per-login pages are not", () => {
  for (const page of ["/dashboard", "/inventory", "/settings/widget", "/leads/LD-001", "/customers/CUST-001"]) assert.equal(isMerchantPage(page), true, page);
  for (const page of ["/", "/start", "/join/abc", "/pay/abc", "/q/abc", "/w/abc", "/api/bff/inventory", "/auth/login", "/dashboards", "/inventoryx"]) {
    assert.equal(isMerchantPage(page), false, page);
  }
});

test("every app folder is either a business page or a known public or per-login one", () => {
  const notBusiness = new Set(["api", "join", "pay", "q", "start", "w", "my", "styles"]);
  const folders = readdirSync(new URL("../app/", import.meta.url), { withFileTypes: true })
    .filter(entry => entry.isDirectory()).map(entry => entry.name);
  for (const folder of folders) {
    if (notBusiness.has(folder)) continue;
    assert.ok(MERCHANT_PAGES.includes(`/${folder}` as (typeof MERCHANT_PAGES)[number]), `app/${folder} must be listed in MERCHANT_PAGES or marked public`);
  }
});

test("a signed-in login without a chosen workspace must choose before a business page", () => {
  assert.equal(needsWorkspaceChoice("/settings/widget", { user: {} } as never), true);
  assert.equal(needsWorkspaceChoice("/settings/widget", { bizpilotWorkspace: { id: "x", name: "Shop" } }), false);
  assert.equal(needsWorkspaceChoice("/settings/widget", null), false, "signed out pages show their own sign-in notice");
  assert.equal(needsWorkspaceChoice("/start", { user: {} } as never), false, "never loops on the start page");
  assert.equal(needsWorkspaceChoice("/pay/abc", { user: {} } as never), false);
});

test("the page to return to stays on this site and on a business page", () => {
  assert.equal(safeNext("/settings/widget"), "/settings/widget");
  assert.equal(safeNext("/invoices?order=ORD-002"), "/invoices?order=ORD-002");
  for (const bad of ["https://evil.example/dashboard", "//evil.example/dashboard", "/\\evil.example", "javascript:alert(1)", "/start", "/pay/abc", "", undefined, ["/inventory"], "/" + "a".repeat(400)]) {
    assert.equal(safeNext(bad), "/dashboard", String(bad));
  }
});

test("the start link remembers the requested page", () => {
  assert.equal(startPath("/settings/widget"), "/start?next=%2Fsettings%2Fwidget");
  assert.equal(startPath("/invoices", "?order=ORD-002"), "/start?next=%2Finvoices%3Forder%3DORD-002");
  assert.equal(startPath("/dashboard"), "/start");
});

test("the proxy sends unchosen sessions to the start page and the start page opens a single workspace", () => {
  const proxy = read("../proxy.ts");
  assert.match(proxy, /needsWorkspaceChoice\(request\.nextUrl\.pathname, session\)/);
  assert.match(proxy, /NextResponse\.redirect\(new URL\(startPath\(/);
  const start = read("../components/StartWorkspace.tsx");
  assert.match(start, /!chosen && workspaces\.length === 1/);
  assert.match(start, /window\.location\.assign\(next\)/);
  assert.doesNotMatch(read("../components/ui/Notice.tsx"), /Access denied/);
});
