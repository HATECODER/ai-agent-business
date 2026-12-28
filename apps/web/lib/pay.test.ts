import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { PAY_TOKEN_PATTERN, parseClaimBody, parsePaymentSettings, whatsappUrl } from "./pay.ts";

const claimRoute = readFileSync(new URL("../app/api/pay/[token]/claim/route.ts", import.meta.url), "utf8");
const payPage = readFileSync(new URL("../components/PayPage.tsx", import.meta.url), "utf8");
const payPageRoute = readFileSync(new URL("../app/pay/[token]/page.tsx", import.meta.url), "utf8");
const bff = readFileSync(new URL("bff.ts", import.meta.url), "utf8");

test("payment reports accept bKash/Nagad with a TrxID or cash on delivery only", () => {
  assert.deepEqual(parseClaimBody({ method: "bkash", trx_id: " ab12cd34ef ", sender_last3: "678" }),
    { method: "bkash", trx_id: "AB12CD34EF", sender_last3: "678" });
  assert.deepEqual(parseClaimBody({ method: "cod", trx_id: "ignored" }), { method: "cod", trx_id: "", sender_last3: "" });
  assert.equal(parseClaimBody({ method: "card", trx_id: "AB12CD34EF", sender_last3: "678" }), null);
  assert.equal(parseClaimBody({ method: "nagad", trx_id: "short", sender_last3: "678" }), null);
  assert.equal(parseClaimBody({ method: "nagad", trx_id: "AB12CD34EF", sender_last3: "67" }), null);
  assert.equal(parseClaimBody({ method: "bkash", trx_id: "<script>x</script>", sender_last3: "678" }), null);
});

test("payment settings keep only valid Bangladeshi mobile numbers", () => {
  assert.deepEqual(parsePaymentSettings({ bkash_number: "+880 1712-345678", nagad_number: "", cod_enabled: true, pay_note: " a  b " }),
    { bkash_number: "01712345678", bkash_type: "payment", nagad_number: null, cod_enabled: true, pay_note: "a b" });
  assert.equal(typeof parsePaymentSettings({ bkash_number: "12345" }), "string");
  assert.equal(typeof parsePaymentSettings({ pay_note: "x".repeat(201) }), "string");
});

test("pay tokens are 22 URL-safe characters and WhatsApp text is fully encoded", () => {
  assert.ok(PAY_TOKEN_PATTERN.test("abcDEF123_-abcDEF123_-"));
  assert.ok(!PAY_TOKEN_PATTERN.test("../../etc/passwd/xxxxxx"));
  const url = whatsappUrl("Due BDT 1,500 & pay: https://x.example/pay/a?b=1\nধন্যবাদ");
  assert.ok(url.startsWith("https://wa.me/?text=") && !url.includes(" ") && !url.includes("&pay"));
});

test("the public pay page checks origin, sends no cookies and is not indexed", () => {
  assert.match(claimRoute, /isTrustedMutationOrigin/);
  assert.match(claimRoute, /PAY_TOKEN_PATTERN\.test\(token\)/);
  assert.match(claimRoute, /parseClaimBody/);
  assert.match(payPage, /credentials: submitPath \? "same-origin" : "omit"/); // a link: no cookies
  assert.doesNotMatch(payPage, /dangerouslySetInnerHTML/);
  assert.match(payPageRoute, /index: false/);
  assert.match(payPageRoute, /referrer: "no-referrer"/);
  // The token goes to the API in a POST body, never in an API URL.
  assert.match(bff, /openLink\("\/api\/v1\/public\/pay\/invoice", token\)/);
  assert.match(bff, /openLink\("\/api\/v1\/public\/quotation", token\)/);
  assert.match(bff, /publicApiPost\(path, \{ token \}\)/);
  assert.doesNotMatch(bff, /public\/(pay|quotation)\/\$\{/);
});

test("the public quotation page follows the same rules", () => {
  const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
  const route = read("../app/api/quote/[token]/route.ts"); const page = read("../components/QuotePage.tsx"); const pageRoute = read("../app/q/[token]/page.tsx");
  assert.match(route, /guardedJson\(request, false\)/); // checks the request origin
  assert.match(route, /PAY_TOKEN_PATTERN\.test\(token\)/);
  assert.match(page, /credentials: submitPath \? "same-origin" : "omit"/); // a link: no cookies
  assert.doesNotMatch(page, /dangerouslySetInnerHTML/);
  assert.match(pageRoute, /index: false/);
  assert.match(pageRoute, /referrer: "no-referrer"/);
});
