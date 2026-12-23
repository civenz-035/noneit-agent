import test from "node:test";
import assert from "node:assert/strict";
import os from "node:os";
import path from "node:path";
import { promises as fs } from "node:fs";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const BIN = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "bin", "ui-comments.mjs");

test("CLI list/clear/print/install-config", async (t) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ui-comments-cli-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const env = { ...process.env, UI_COMMENTS_STORE: path.join(dir, "comments.json") };

  const empty = await run("node", [BIN, "list", "--json"], { env });
  assert.deepEqual(JSON.parse(empty.stdout), { comments: [], lastId: 0 });

  await fs.writeFile(env.UI_COMMENTS_STORE, JSON.stringify({ nextId: 2, comments: [{ id: 1, selector: ".btn", comment: "round corners" }] }));
  const listed = await run("node", [BIN, "print"], { env });
  assert.match(listed.stdout, /round corners/);

  const cleared = await run("node", [BIN, "clear"], { env });
  assert.match(cleared.stdout, /Cleared 1/);

  const config = await run("node", [BIN, "install-config"], { env });
  const parsed = JSON.parse(config.stdout);
  assert.deepEqual(parsed.mcpServers["ui-comments"].args.slice(-1), ["mcp"]);
});
