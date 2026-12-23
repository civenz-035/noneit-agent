import test from "node:test";
import assert from "node:assert/strict";
import os from "node:os";
import path from "node:path";
import { promises as fs } from "node:fs";
import { CommentStore } from "../src/store.mjs";
import { startBridge } from "../src/bridge.mjs";

async function setup() {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ui-comments-"));
  const store = new CommentStore(path.join(dir, "comments.json"));
  const server = await startBridge({ port: 0, store });
  const base = `http://127.0.0.1:${server.address().port}`;
  return { base, server, store, dir, cleanup: async () => { server.close(); await fs.rm(dir, { recursive: true, force: true }); } };
}

test("bridge ingests a comment and lists it", async (t) => {
  const { base, cleanup } = await setup();
  t.after(cleanup);
  const payload = { selector: "button.cta", path: "body > button.cta", tag: "button", comment: "make it green", url: "http://x/" };
  const res = await fetch(`${base}/comments`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  assert.equal(res.status, 201);
  assert.equal(res.headers.get("access-control-allow-origin"), "*");
  const entry = await res.json();
  assert.equal(entry.id, 1);
  assert.equal(entry.comment, "make it green");

  const list = await (await fetch(`${base}/comments`)).json();
  assert.equal(list.comments.length, 1);
  assert.equal(list.lastId, 1);

  const del = await (await fetch(`${base}/comments`, { method: "DELETE" })).json();
  assert.equal(del.removed, 1);
});

test("bridge rejects invalid payloads", async (t) => {
  const { base, cleanup } = await setup();
  t.after(cleanup);
  const res = await fetch(`${base}/comments`, { method: "POST", body: "{not json" });
  assert.equal(res.status, 400);
  const empty = await fetch(`${base}/comments`, { method: "POST", body: JSON.stringify({ selector: "a" }) });
  assert.equal(empty.status, 400);
});

test("bridge serves the embeddable widget", async (t) => {
  const { base, cleanup } = await setup();
  t.after(cleanup);
  const res = await fetch(`${base}/widget.js`);
  assert.equal(res.status, 200);
  const text = await res.text();
  assert.match(text, /window\.UIComments/);
});
