import assert from "node:assert/strict";
import test from "node:test";

import { relayJson } from "./bff-relay.ts";
import { parseEvent, readReply } from "./chat-stream.ts";

const event = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

/** An event stream whose bytes arrive `size` at a time, so letters and events are cut anywhere. */
function stream(text: string, size: number): Response {
  const bytes = new TextEncoder().encode(text);
  const body = new ReadableStream({ start(controller) {
    for (let at = 0; at < bytes.length; at += size) controller.enqueue(bytes.slice(at, at + size));
    controller.close();
  } });
  return new Response(body, { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
}

test("words arrive one by one and the finished reply comes last, however the bytes are cut", async () => {
  const reply = { status: "answered", reply: "দাম ৮৫০ টাকা।", position: 2, waiting: false };
  const text = event("writing", {}) + ["দাম", " ৮৫০", " টাকা।"].map(word => event("word", { text: word })).join("") + event("done", reply);
  for (const size of [1, 7, 10_000]) {
    const seen: string[] = [];
    assert.deepEqual(await readReply(stream(text, size), now => seen.push(now)), { status: 200, payload: reply });
    assert.deepEqual(seen, ["দাম", "দাম ৮৫০", "দাম ৮৫০ টাকা।"]);
  }
});

test("an error event, a cut stream and a plain JSON answer are told apart", async () => {
  const none = () => {};
  assert.deepEqual(await readReply(stream(event("error", { detail: "Closed." }), 9), none), { status: 503, payload: { detail: "Closed." } });
  assert.equal((await readReply(stream(event("word", { text: "It is" }), 9), none)).status, 0);
  assert.deepEqual(await readReply(Response.json({ detail: "Slow down." }, { status: 429 }), none), { status: 429, payload: { detail: "Slow down." } });
  assert.equal(parseEvent(": ping"), null);
  assert.equal(parseEvent("event: word\ndata: not json"), null);
});

test("the BFF passes a stream on as it comes, uncompressed and never cached", async () => {
  const relayed = await relayJson(stream(event("writing", {}), 4));
  assert.match(relayed.headers.get("content-type") ?? "", /^text\/event-stream/);
  assert.equal(relayed.headers.get("cache-control"), "no-store, no-transform");
  assert.equal(await relayed.text(), event("writing", {}));
});
