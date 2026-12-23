import http from "node:http";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { normalizeContext } from "./schema.mjs";
import { CommentStore } from "./store.mjs";

export const DEFAULT_PORT = 43117;
const CLIENT_PATH = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "client", "ui-comments.js");

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function send(res, status, body, type = "application/json") {
  const payload = typeof body === "string" ? body : JSON.stringify(body);
  res.writeHead(status, { "Content-Type": `${type}; charset=utf-8`, ...CORS });
  res.end(payload);
}

async function readBody(req, limit = 64 * 1024) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw new Error("payload too large");
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

export function createBridgeServer({ store = new CommentStore(), port = DEFAULT_PORT } = {}) {
  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, "http://127.0.0.1");
      if (req.method === "OPTIONS") return send(res, 204, "");
      if (url.pathname === "/health") return send(res, 200, { ok: true, port: server.address()?.port ?? port });
      if (url.pathname === "/widget.js") {
        return send(res, 200, readFileSync(CLIENT_PATH, "utf8"), "application/javascript");
      }
      if (url.pathname === "/comments" && req.method === "POST") {
        let payload;
        try {
          payload = JSON.parse(await readBody(req));
        } catch {
          return send(res, 400, { error: "invalid JSON body" });
        }
        const normalized = normalizeContext(payload);
        if (!normalized) return send(res, 400, { error: "comment and selector are required" });
        const entry = await store.add(normalized);
        return send(res, 201, entry);
      }
      if (url.pathname === "/comments" && req.method === "GET") {
        const since = Number(url.searchParams.get("since")) || 0;
        const limit = Number(url.searchParams.get("limit")) || 100;
        return send(res, 200, await store.list({ since, limit }));
      }
      if (url.pathname === "/comments" && req.method === "DELETE") {
        const removed = await store.clear();
        return send(res, 200, { removed });
      }
      return send(res, 404, { error: "not found" });
    } catch (error) {
      return send(res, 500, { error: String(error && error.message ? error.message : error) });
    }
  });
  return server;
}

export function startBridge({ port = Number(process.env.UI_COMMENTS_PORT) || DEFAULT_PORT, store, host = "127.0.0.1" } = {}) {
  const server = createBridgeServer({ store, port });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => resolve(server));
  });
}
