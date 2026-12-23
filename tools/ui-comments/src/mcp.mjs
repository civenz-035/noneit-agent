import { CommentStore } from "./store.mjs";
import { formatMarkdown, formatComment } from "./format.mjs";

export const PROTOCOL_VERSION = "2024-11-05";

const TOOLS = [
  {
    name: "ui_comments_list",
    description:
      "List UI comments the user attached from the element inspector. Each entry has the element selector, page URL, computed styles, accessibility info and the user's comment.",
    inputSchema: {
      type: "object",
      properties: {
        since: { type: "number", description: "Only return comments with id greater than this" },
        limit: { type: "number", description: "Max comments to return (default 50)" },
      },
    },
  },
  {
    name: "ui_comments_wait",
    description:
      "Wait until the user attaches a new UI comment from the element inspector, then return it. Call this when the user says they commented on the preview or asks you to wait for feedback.",
    inputSchema: {
      type: "object",
      properties: {
        since: { type: "number", description: "Return only comments with id greater than this (default: now)" },
        timeout_sec: { type: "number", description: "Seconds to wait, 1-300 (default 60)" },
      },
    },
  },
  {
    name: "ui_comments_clear",
    description: "Clear all stored UI comments after you have handled them.",
    inputSchema: { type: "object", properties: {} },
  },
];

const textResult = (text) => ({ content: [{ type: "text", text }] });

export async function callTool(name, args = {}, { store = new CommentStore() } = {}) {
  if (name === "ui_comments_list") {
    const { comments, lastId } = await store.list({
      since: Number(args.since) || 0,
      limit: Number(args.limit) || 50,
    });
    return textResult(comments.length ? `${formatMarkdown(comments)}\n\n(lastId: ${lastId})` : `No UI comments. (lastId: ${lastId})`);
  }
  if (name === "ui_comments_wait") {
    let since = Number(args.since);
    if (!Number.isFinite(since) || since <= 0) {
      const current = await store.list({ limit: 0 });
      since = current.lastId;
    }
    const timeoutSec = Math.min(300, Math.max(1, Number(args.timeout_sec) || 60));
    const result = await store.wait({ since, timeoutMs: timeoutSec * 1000 });
    if (result.timedOut) return textResult(`No new UI comments within ${timeoutSec}s. (lastId: ${result.lastId})`);
    return textResult(`${formatMarkdown(result.comments)}\n\n(lastId: ${result.lastId})`);
  }
  if (name === "ui_comments_clear") {
    const removed = await store.clear();
    return textResult(`Cleared ${removed} UI comment(s).`);
  }
  return null;
}

export async function handleRpc(message, { store = new CommentStore() } = {}) {
  const { id, method, params } = message || {};
  if (method === "initialize") {
    return {
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: params?.protocolVersion || PROTOCOL_VERSION,
        capabilities: { tools: {} },
        serverInfo: { name: "ui-comments", version: "0.1.0" },
      },
    };
  }
  if (method === "notifications/initialized" || method === "notifications/cancelled") return null;
  if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
  if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: TOOLS } };
  if (method === "tools/call") {
    try {
      const result = await callTool(params?.name, params?.arguments || {}, { store });
      if (!result) {
        return { jsonrpc: "2.0", id, result: { content: [{ type: "text", text: `Unknown tool: ${params?.name}` }], isError: true } };
      }
      return { jsonrpc: "2.0", id, result };
    } catch (error) {
      return {
        jsonrpc: "2.0",
        id,
        result: { content: [{ type: "text", text: `Error: ${error?.message || error}` }], isError: true },
      };
    }
  }
  if (id === undefined) return null;
  return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
}

export function startMcpStdio({ store = new CommentStore(), input = process.stdin, output = process.stdout } = {}) {
  let buffer = "";
  input.setEncoding("utf8");
  input.on("data", async (chunk) => {
    buffer += chunk;
    let index;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (!line) continue;
      let message;
      try {
        message = JSON.parse(line);
      } catch {
        output.write(JSON.stringify({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }) + "\n");
        continue;
      }
      const response = await handleRpc(message, { store });
      if (response) output.write(JSON.stringify(response) + "\n");
    }
  });
}
