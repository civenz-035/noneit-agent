#!/usr/bin/env node
import { fileURLToPath } from "node:url";
import { CommentStore, defaultStorePath } from "../src/store.mjs";
import { formatMarkdown } from "../src/format.mjs";
import { startBridge, DEFAULT_PORT } from "../src/bridge.mjs";
import { startMcpStdio } from "../src/mcp.mjs";

const BIN_PATH = fileURLToPath(import.meta.url);

function parseArgs(argv) {
  const args = { _: [] };
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token.startsWith("--")) {
      const key = token.slice(2);
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith("--")) {
        args[key] = next;
        i += 1;
      } else {
        args[key] = true;
      }
    } else {
      args._.push(token);
    }
  }
  return args;
}

function usage() {
  return `ui-comments — point-and-comment UI inspector for any AI agent

Usage:
  ui-comments serve [--port ${DEFAULT_PORT}]      Run the local bridge (serves widget.js + collects comments)
  ui-comments mcp                                 Run the MCP stdio server (for Claude Code, Cursor, ...)
  ui-comments list [--since ID] [--limit N] [--json]
  ui-comments wait [--since ID] [--timeout SEC] [--json]
  ui-comments clear
  ui-comments print                               Markdown of all pending comments
  ui-comments snippet [--port ${DEFAULT_PORT}]    <script> tag to embed in a previewed page
  ui-comments install-config [--agent claude|cursor|vscode|generic] [--port ${DEFAULT_PORT}]

Env:
  UI_COMMENTS_PORT   bridge port (default ${DEFAULT_PORT})
  UI_COMMENTS_STORE  JSON store path (default ${defaultStorePath()})
`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const command = args._[0] || "help";
  const store = new CommentStore();
  const port = Number(args.port) || Number(process.env.UI_COMMENTS_PORT) || DEFAULT_PORT;

  if (command === "serve") {
    const server = await startBridge({ port, store });
    const actual = server.address().port;
    console.log(`ui-comments bridge listening on http://127.0.0.1:${actual}`);
    console.log(`Embed in any previewed page:\n  <script src="http://127.0.0.1:${actual}/widget.js"></script>`);
    console.log(`Store: ${store.filePath}`);
    return;
  }
  if (command === "mcp") {
    startMcpStdio({ store });
    return;
  }
  if (command === "list") {
    const result = await store.list({ since: Number(args.since) || 0, limit: Number(args.limit) || 50 });
    if (args.json) console.log(JSON.stringify(result, null, 2));
    else if (!result.comments.length) console.log("No UI comments.");
    else console.log(`${formatMarkdown(result.comments)}\n\n(lastId: ${result.lastId})`);
    return;
  }
  if (command === "wait") {
    let since = Number(args.since);
    if (!Number.isFinite(since) || since <= 0) since = (await store.list({ limit: 0 })).lastId;
    const timeoutSec = Math.max(1, Number(args.timeout) || 60);
    const result = await store.wait({ since, timeoutMs: timeoutSec * 1000 });
    if (args.json) console.log(JSON.stringify(result, null, 2));
    else if (result.timedOut) console.log(`No new UI comments within ${timeoutSec}s. (lastId: ${result.lastId})`);
    else console.log(`${formatMarkdown(result.comments)}\n\n(lastId: ${result.lastId})`);
    if (result.timedOut) process.exitCode = 2;
    return;
  }
  if (command === "clear") {
    const removed = await store.clear();
    console.log(`Cleared ${removed} UI comment(s).`);
    return;
  }
  if (command === "print") {
    const { comments } = await store.list({ limit: 0 });
    console.log(formatMarkdown(comments));
    return;
  }
  if (command === "snippet") {
    console.log(`<script src="http://127.0.0.1:${port}/widget.js"></script>`);
    return;
  }
  if (command === "install-config") {
    const agent = args.agent || "generic";
    const entry = { command: "node", args: [BIN_PATH, "mcp"] };
    if (agent === "vscode") {
      console.log(JSON.stringify({ servers: { "ui-comments": { type: "stdio", ...entry } } }, null, 2));
    } else if (agent === "claude") {
      console.log(`claude mcp add ui-comments -- node ${BIN_PATH} mcp`);
    } else {
      console.log(JSON.stringify({ mcpServers: { "ui-comments": entry } }, null, 2));
    }
    return;
  }
  if (command === "help" || command === "--help" || command === "-h") {
    console.log(usage());
    return;
  }
  console.error(`Unknown command: ${command}\n`);
  console.error(usage());
  process.exitCode = 1;
}

main().catch((error) => {
  console.error(error?.message || error);
  process.exitCode = 1;
});
