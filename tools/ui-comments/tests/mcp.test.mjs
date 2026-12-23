import test from "node:test";
import assert from "node:assert/strict";
import os from "node:os";
import path from "node:path";
import { promises as fs } from "node:fs";
import { CommentStore } from "../src/store.mjs";
import { handleRpc } from "../src/mcp.mjs";

async function tmpStore(t) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ui-comments-mcp-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  return new CommentStore(path.join(dir, "comments.json"));
}

test("initialize and tools/list", async (t) => {
  const store = await tmpStore(t);
  const init = await handleRpc({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2024-11-05" } }, { store });
  assert.equal(init.result.serverInfo.name, "ui-comments");
  const list = await handleRpc({ jsonrpc: "2.0", id: 2, method: "tools/list" }, { store });
  assert.deepEqual(list.result.tools.map((t) => t.name), ["ui_comments_list", "ui_comments_wait", "ui_comments_clear"]);
});

test("tools/call list returns markdown and handles clear", async (t) => {
  const store = await tmpStore(t);
  await store.add({ selector: "#hero h1", comment: "bigger title", page: "Home" });
  const res = await handleRpc({ jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "ui_comments_list", arguments: {} } }, { store });
  const text = res.result.content[0].text;
  assert.match(text, /#hero h1/);
  assert.match(text, /bigger title/);
  assert.match(text, /lastId: 1/);

  const cleared = await handleRpc({ jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "ui_comments_clear", arguments: {} } }, { store });
  assert.match(cleared.result.content[0].text, /Cleared 1/);
});

test("ui_comments_wait returns a comment added while waiting", async (t) => {
  const store = await tmpStore(t);
  const pending = handleRpc({ jsonrpc: "2.0", id: 5, method: "tools/call", params: { name: "ui_comments_wait", arguments: { timeout_sec: 5 } } }, { store });
  await new Promise((r) => setTimeout(r, 150));
  await store.add({ selector: ".price", comment: "show VAT" });
  const res = await pending;
  assert.match(res.result.content[0].text, /\.price/);
  assert.match(res.result.content[0].text, /show VAT/);
});

test("ui_comments_wait times out cleanly", async (t) => {
  const store = await tmpStore(t);
  const res = await handleRpc({ jsonrpc: "2.0", id: 6, method: "tools/call", params: { name: "ui_comments_wait", arguments: { since: 0, timeout_sec: 1 } } }, { store });
  assert.match(res.result.content[0].text, /No new UI comments within 1s/);
});

test("unknown method returns JSON-RPC error", async (t) => {
  const store = await tmpStore(t);
  const res = await handleRpc({ jsonrpc: "2.0", id: 7, method: "nope" }, { store });
  assert.equal(res.error.code, -32601);
});
