import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import test from "node:test";

import { chatLink, embedSnippet, frameAncestors, hostOrigin, mergeLines, parseWidgetSettings, splitOrigins, visitorAddress, widgetCall, widgetKeyFromPath } from "./widget.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const KEY = "k".repeat(22);

test("only the shop's own websites may frame the chat, and bad data means none", () => {
  assert.equal(frameAncestors({ allowed_origins: ["https://shop.example", "https://www.shop.example:8443"] }), "https://shop.example https://www.shop.example:8443");
  for (const bad of [null, {}, { allowed_origins: [] }, { allowed_origins: ["https://a.example; script-src *"] }, { allowed_origins: ["*"] }, { allowed_origins: ["https://*.example"] }, { allowed_origins: Array(6).fill("https://a.example") }]) {
    assert.equal(frameAncestors(bad), "'none'");
  }
});

test("only the chat page itself gets the per-shop frame rule", () => {
  assert.equal(widgetKeyFromPath(`/w/${KEY}`), KEY);
  for (const path of ["/w/short", `/w/${KEY}/x`, "/dashboard", `/x/w/${KEY}`]) assert.equal(widgetKeyFromPath(path), null);
  assert.match(read("../next.config.ts"), /source: "\/\(\(\?!w\/\)\.\*\)", headers: \[\{ key: "X-Frame-Options", value: "DENY" \}\]/);
});

test("the browser's own record of the host page wins over the address bar", () => {
  assert.equal(hostOrigin("https://real.example", "https://claimed.example"), "https://real.example");
  assert.equal(hostOrigin(undefined, "https://shop.example"), "https://shop.example");
  assert.equal(hostOrigin(undefined, "javascript:alert(1)"), "");
});

test("chat calls are checked and only known fields go on", () => {
  assert.deepEqual(widgetCall("message", { token: KEY, message: "hi", role: "owner" }), { path: "/api/v1/public/widget/session/message", body: { token: KEY, message: "hi" } });
  assert.deepEqual(widgetCall("session", { key: KEY, origin: "https://shop.example", turnstile_token: "t" })?.path, `/api/v1/public/widget/${KEY}/session`);
  assert.equal(widgetCall("message", { token: KEY, message: "x".repeat(1001) }), null);
  assert.equal(widgetCall("message", { token: "../../../members/aaaaaa", message: "hi" }), null);
  assert.equal(widgetCall("messages", { token: KEY, after: -1 }), null);
  assert.equal(widgetCall("delete", { token: KEY }), null);
  assert.equal(visitorAddress("1.2.3.4, 10.0.0.1"), "1.2.3.4");
  const route = read("../app/api/widget/[action]/route.ts");
  assert.match(route, /guardedJson/);
  assert.doesNotMatch(route, /getAccessToken|getSession/);
});

test("messages read twice or out of order show once, in order", () => {
  const line = (position: number | null, body: string) => ({ position, role: "customer" as const, body });
  const one = [line(1, "a"), line(2, "b")];
  assert.equal(mergeLines(one, [{ position: 2, role: "agent", body: "b" }]), one);
  assert.deepEqual(mergeLines([line(1, "a"), line(4, "d"), line(null, "local copy")], [{ position: 3, role: "owner", body: "c" }]).map(l => l.position), [1, 3, 4]);
});

test("the chat sends no cookies and renders text only", () => {
  const chat = read("../components/WidgetChat.tsx");
  assert.match(chat, /credentials: "omit"/);
  assert.doesNotMatch(chat, /dangerouslySetInnerHTML|document\.cookie|localStorage/);
});

test("widget.js is small and leaves the shop's page alone", () => {
  const source = read("../public/widget.js");
  assert.ok(statSync(new URL("../public/widget.js", import.meta.url)).size < 15 * 1024);
  assert.doesNotMatch(source, /cookie[^s]|localStorage|innerHTML|querySelector|postMessage|eval\(/);
  assert.match(source, /attachShadow/);
  assert.equal(embedSnippet("https://app.example", KEY), `<script src="https://app.example/widget.js" data-bizpilot-key="${KEY}" async></script>`);
});

test("settings are checked before they are saved", () => {
  const body = { enabled: true, allowed_origins: ["https://shop.example"], greeting_en: "Hi", greeting_bn: "", daily_message_cap: 300, record_version: 0 };
  assert.deepEqual(parseWidgetSettings({ ...body, public_key: "mine" }), body);
  assert.equal(parseWidgetSettings({ ...body, allowed_origins: Array(6).fill("https://a.example") }), null);
  assert.equal(parseWidgetSettings({ ...body, daily_message_cap: 1.5 }), null);
});

test("the shop's chat link is BizPilot's own address, kept apart from its websites", () => {
  const app = "https://app.example";
  assert.equal(chatLink(app, KEY), `${app}/w/${KEY}`);
  assert.deepEqual(splitOrigins([app, "https://shop.example"], app), { hosted: true, websites: ["https://shop.example"] });
  assert.deepEqual(splitOrigins(["https://shop.example"], app), { hosted: false, websites: ["https://shop.example"] });
  assert.deepEqual(splitOrigins([], ""), { hosted: false, websites: [] });
  // Only a page that is not in a frame may say it is BizPilot's own.
  assert.match(read("../components/WidgetChat.tsx"), /const alone = window\.top === window;\s+const ancestor = alone \? location\.origin/);
});
