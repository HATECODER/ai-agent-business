import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  CUSTOMER_SIGN_UP, isShopId, orderLabel, parseLinkBody, parsePortalInvite, parsePortalTarget, portalLinkLabel, portalQuery,
  quoteLabel, takaFromMinor,
} from "./customer-area.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const TOKEN = "abcdefghijklmnopqrstuv";

test("only a known link kind with a well-formed token may be sent", () => {
  assert.deepEqual(parseLinkBody({ kind: "invite", token: TOKEN }), { kind: "invite", token: TOKEN });
  assert.deepEqual(parseLinkBody({ kind: "quote", token: TOKEN }), { kind: "quote", token: TOKEN });
  for (const body of [
    {}, { kind: "invite" }, { kind: "admin", token: TOKEN }, { kind: "invite", token: TOKEN + "x" },
    { kind: "invite", token: "abc/../defghijklmnopqrs" }, { kind: "invite", token: 42 }, { kind: ["invite"], token: TOKEN },
  ]) assert.equal(parseLinkBody(body as Record<string, unknown>), null, JSON.stringify(body));
});

test("shop ids are lowercase uuids", () => {
  assert.equal(isShopId("6f1c1c1e-2b9e-4b8a-9a5b-0c1d2e3f4a5b"), true);
  assert.equal(isShopId("6F1C1C1E-2B9E-4B8A-9A5B-0C1D2E3F4A5B"), false);
  assert.equal(isShopId("../dashboard"), false);
});

test("amounts show taka, paisa only when present", () => {
  assert.equal(takaFromMinor(0), "৳0");
  assert.equal(takaFromMinor(150000), "৳1,500");
  assert.equal(takaFromMinor(150050), "৳1,500.50");
  assert.equal(takaFromMinor(7), "৳0.07");
});

test("quotation and order labels speak to the customer", () => {
  assert.equal(quoteLabel({ status: "sent", valid_until: "2026-12-01" }, "2026-12-29"), "Expired");
  assert.equal(quoteLabel({ status: "sent", valid_until: "2026-12-29" }, "2026-12-29"), "Sent to you");
  assert.equal(quoteLabel({ status: "accepted", valid_until: "2026-12-01" }, "2026-12-29"), "Accepted");
  assert.equal(orderLabel({ status: "confirmed", outstanding_minor: 50000 }), "Confirmed · ৳500 due");
  assert.equal(orderLabel({ status: "delivered", outstanding_minor: 0 }), "Delivered · Paid");
  assert.equal(orderLabel({ status: "cancelled", outstanding_minor: 50000 }), "Cancelled");
});

test("customer sign-up lands in the customer area, never business creation", () => {
  assert.match(CUSTOMER_SIGN_UP, /screen_hint=signup/);
  assert.match(CUSTOMER_SIGN_UP, /returnTo=\/my$/);
  assert.match(read("../components/landing/Landing.tsx"), /CUSTOMER_SIGN_UP/);
  for (const path of [
    "../app/my/page.tsx", "../app/my/[shopId]/page.tsx", "../app/my/join/[token]/page.tsx",
    "../components/customer/CustomerFrame.tsx", "../components/customer/CustomerHome.tsx",
    "../components/customer/CustomerShopPage.tsx", "../components/customer/CustomerJoin.tsx",
  ]) {
    const source = read(path);
    assert.doesNotMatch(source, /Create your business|AppShell/, path);
  }
  for (const path of ["../app/my/page.tsx", "../app/my/[shopId]/page.tsx", "../app/my/join/[token]/page.tsx"]) {
    assert.match(read(path), /index: false/, path);
  }
  assert.match(read("../app/my/join/[token]/page.tsx"), /no-referrer/);
});

test("the link route checks origin and body, and the API asks only for a login", () => {
  const route = read("../app/api/my/links/route.ts");
  assert.match(route, /guardedJson\(request, true\)/);
  assert.match(route, /parseLinkBody/);
  const api = read("../../../backend/app/customer_api.py");
  const myRoutes = api.match(/@router\.\w+\("\/api\/v1\/my[\s\S]*?(?=@router|return router)/g) ?? [];
  assert.equal(myRoutes.length, 11);
  for (const route of myRoutes) {
    assert.match(route, /Depends\(require_identity\)/);
    assert.doesNotMatch(route, /require_tenant_authority/);
  }
});

test("the shop names exactly one customer or lead, with a safe key", () => {
  assert.deepEqual(parsePortalTarget({ customer_key: "CUST-001" }), { customer_key: "CUST-001" });
  assert.deepEqual(parsePortalTarget({ lead_key: "LD-0001" }), { lead_key: "LD-0001" });
  for (const bad of [{}, { customer_key: "CUST-001", lead_key: "LD-0001" }, { customer_key: "../x" }, { lead_key: "a b" },
    { customer_key: "C".repeat(41) }, { customer_key: 7 }]) assert.equal(parsePortalTarget(bad), null, JSON.stringify(bad));
  assert.equal(portalQuery({ lead_key: "LD-0001" }), "lead_key=LD-0001");
});

test("a portal invitation may bind one email", () => {
  assert.deepEqual(parsePortalInvite({ customer_key: "CUST-001" }), { customer_key: "CUST-001" });
  assert.deepEqual(parsePortalInvite({ customer_key: "CUST-001", email: "" }), { customer_key: "CUST-001" });
  assert.deepEqual(parsePortalInvite({ lead_key: "LD-1", email: " Buyer@Example.COM " }), { lead_key: "LD-1", email: "buyer@example.com" });
  for (const bad of [{ customer_key: "CUST-001", email: "nope" }, { customer_key: "CUST-001", email: ["a@b.co"] }, { email: "a@b.co" }]) {
    assert.equal(parsePortalInvite(bad as Record<string, unknown>), null, JSON.stringify(bad));
  }
});

test("each grant says plainly what the customer can see", () => {
  assert.equal(portalLinkLabel({ scope: "quotation", document_key: "QT-0001", linked_via: "quote_link" }), "Quotation QT-0001 only");
  assert.equal(portalLinkLabel({ scope: "order", document_key: null, linked_via: "pay_link" }), "One invoice only");
  assert.equal(portalLinkLabel({ scope: "history", document_key: null, linked_via: "invite" }), "Full history with your shop");
});

test("quotation and pay pages offer saving only when sign-in is set up", () => {
  for (const path of ["../app/q/[token]/page.tsx", "../app/pay/[token]/page.tsx"]) {
    const source = read(path);
    assert.match(source, /customerSignedIn\(\)/, path);
    assert.match(source, /signedIn === null \? null/, path);
  }
  const save = read("../components/customer/SaveToAccount.tsx");
  assert.match(save, /\/api\/my\/links/);
  assert.match(save, /returnTo=\$\{back\}/);
});

test("portal routes check origin and input; the API checks the role", () => {
  assert.match(read("../app/api/bff/customer-portal/invitations/route.ts"), /guardedJson\(request, true\)[\s\S]*parsePortalInvite/);
  assert.match(read("../app/api/bff/customer-portal/[kind]/[id]/revoke/route.ts"), /guardedJson\(request, false\)[\s\S]*UUID_PATTERN/);
  assert.match(read("../app/api/bff/customer-portal/route.ts"), /parsePortalTarget/);
  const api = read("../../../backend/app/customer_api.py");
  assert.match(api, /customer-portal[\s\S]*require_tenant_authority/);
});

test("documents open in the customer area only through the customer's own login", () => {
  const accept = read("../app/api/my/shops/[shopId]/quotations/[quoteKey]/accept/route.ts");
  assert.match(accept, /guardedJson\(request, false\)[\s\S]*isShopId[\s\S]*DOC_KEY_PATTERN/);
  const claim = read("../app/api/my/shops/[shopId]/invoices/[orderKey]/claim/route.ts");
  assert.match(claim, /guardedJson\(request, true\)[\s\S]*parseClaimBody/);
  for (const path of ["../app/my/[shopId]/q/[quoteKey]/page.tsx", "../app/my/[shopId]/pay/[orderKey]/page.tsx"]) {
    const page = read(path);
    assert.match(page, /index: false/, path);
    assert.match(page, /token=""/, path); // no link token reaches the browser
    assert.match(page, /submitPath=\{`\/api\/my\/shops\//, path);
  }
  for (const path of ["../app/q/[token]/page.tsx", "../app/pay/[token]/page.tsx"]) {
    assert.doesNotMatch(read(path), /submitPath/, path); // a public link page never sends cookies
  }
  for (const path of ["../components/QuotePage.tsx", "../components/PayPage.tsx"]) {
    assert.match(read(path), /credentials: submitPath \? "same-origin" : "omit"/, path);
  }
});

test("the customer chat goes through the customer's session, never a visitor check or a link", () => {
  const route = read("../app/api/my/shops/[shopId]/chat/[action]/route.ts");
  assert.match(route, /guardedJson\(request, true\)[\s\S]*isShopId[\s\S]*CHAT_ACTIONS/);
  assert.match(route, /MAX_CHAT_CHARS/);
  const chat = read("../components/customer/CustomerChat.tsx");
  assert.match(chat, /credentials: "same-origin"/);
  assert.doesNotMatch(chat, /turnstile|sessionStorage|localStorage/i); // the session token stays in memory
  const api = read("../../../backend/app/customer_api.py");
  assert.match(api, /_own_chat\(request, signed_in, shop_id, body\.token\)[\s\S]*signed_in=True/);
});
