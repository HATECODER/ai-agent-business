import assert from "node:assert/strict";
import { test } from "node:test";

import { accountFor, nextTheme, parseSidebar, parseTheme, preferenceCookie } from "./ui-prefs.ts";

test("theme cookie accepts only known values", () => {
  assert.equal(parseTheme("dark"), "dark");
  assert.equal(parseTheme("light"), "light");
  assert.equal(parseTheme(undefined), "system");
  assert.equal(parseTheme("<script>"), "system");
});

test("theme button cycles system, light, dark", () => {
  assert.equal(nextTheme("system"), "light");
  assert.equal(nextTheme("light"), "dark");
  assert.equal(nextTheme("dark"), "system");
});

test("sidebar cookie defaults to expanded", () => {
  assert.equal(parseSidebar("collapsed"), "collapsed");
  assert.equal(parseSidebar("anything"), "expanded");
});

test("preference cookies carry no identity words and stay on this site", () => {
  const cookie = preferenceCookie("bp_theme", "dark", true);
  assert.match(cookie, /SameSite=Lax/u);
  assert.match(cookie, /Secure/u);
  assert.doesNotMatch(cookie.split(";")[0], /session|auth|token/iu);
});

test("top bar account control follows the page state", () => {
  assert.equal(accountFor("ready"), "signed_in");
  assert.equal(accountFor("denied"), "signed_in");
  assert.equal(accountFor("signed_out"), "signed_out");
  assert.equal(accountFor("unavailable"), "unknown");
  assert.equal(accountFor("configuration"), "unknown");
});

test("landing language cookie accepts only en or bn and has a safe name", async () => {
  const { LANG_COOKIE, parseLang } = await import("./ui-prefs.ts");
  assert.equal(parseLang("bn"), "bn");
  assert.equal(parseLang("fr"), "en");
  assert.equal(parseLang(undefined), "en");
  assert.doesNotMatch(LANG_COOKIE, /session|auth|token/i);
});

test("landing copy keeps both languages complete and makes no pricing or testimonial claims", async () => {
  const { LANDING_COPY } = await import("./landing-copy.ts");
  const shape = (value: unknown): unknown => Array.isArray(value) ? value.map(shape) : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, shape(v)])) : typeof value;
  assert.deepEqual(shape(LANDING_COPY.bn), shape(LANDING_COPY.en));
  const text = JSON.stringify(LANDING_COPY);
  assert.doesNotMatch(text, /\$|per month|\/mo|testimonial|trusted by|customers love/i);
});
