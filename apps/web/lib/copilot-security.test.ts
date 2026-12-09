import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const chat = readFileSync(new URL("../components/AgentChat.tsx", import.meta.url), "utf8");
const assistantRoute = readFileSync(new URL("../app/api/bff/assistant/chat/route.ts", import.meta.url), "utf8");
const copilotRoute = readFileSync(new URL("../app/api/bff/copilot/route.ts", import.meta.url), "utf8");
const bff = readFileSync(new URL("bff.ts", import.meta.url), "utf8");

test("Assistant BFF keeps same-origin and input bounds server-side", () => {
  assert.match(assistantRoute, /isTrustedMutationOrigin/);
  assert.match(assistantRoute, /Request origin denied/);
  assert.match(assistantRoute, /parseChatBody/);
  assert.match(assistantRoute, /status: 422/);
  assert.match(bff, /\/api\/v1\/assistant\/chat/);
});

test("Assistant chat renders answers as text and never holds a token", () => {
  assert.doesNotMatch(chat, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(chat, /Authorization:\s*`Bearer/);
});

test("deterministic Copilot API stays behind the same checks", () => {
  assert.match(copilotRoute, /isTrustedMutationOrigin/);
  assert.match(copilotRoute, /message\.length > 500/);
  assert.match(bff, /auth0\.getSession/);
  assert.match(bff, /\/api\/v1\/copilot\/query/);
});
