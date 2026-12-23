import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";

export function defaultStorePath() {
  return process.env.UI_COMMENTS_STORE || path.join(os.homedir(), ".ui-comments", "comments.json");
}

const empty = () => ({ nextId: 1, comments: [] });

export class CommentStore {
  constructor(filePath = defaultStorePath()) {
    this.filePath = filePath;
    this.queue = Promise.resolve();
  }

  async _read() {
    try {
      const raw = await fs.readFile(this.filePath, "utf8");
      const data = JSON.parse(raw);
      if (!data || !Array.isArray(data.comments)) return empty();
      return { nextId: Number(data.nextId) || data.comments.length + 1, comments: data.comments };
    } catch (error) {
      if (error && error.code === "ENOENT") return empty();
      if (error instanceof SyntaxError) return empty();
      throw error;
    }
  }

  _write(data) {
    this.queue = this.queue.then(async () => {
      await fs.mkdir(path.dirname(this.filePath), { recursive: true });
      const tmp = `${this.filePath}.${process.pid}.tmp`;
      await fs.writeFile(tmp, JSON.stringify(data, null, 2), "utf8");
      await fs.rename(tmp, this.filePath);
    });
    return this.queue;
  }

  async add(context) {
    const data = await this._read();
    const entry = { id: data.nextId, receivedAt: new Date().toISOString(), ...context };
    data.nextId += 1;
    data.comments.push(entry);
    if (data.comments.length > 500) data.comments = data.comments.slice(-500);
    await this._write(data);
    return entry;
  }

  async list({ since = 0, limit = 100 } = {}) {
    const data = await this._read();
    const after = Number(since) || 0;
    const items = data.comments.filter((item) => item.id > after);
    const trimmed = limit > 0 ? items.slice(-limit) : items;
    return { comments: trimmed, lastId: data.nextId - 1 };
  }

  async clear() {
    const data = await this._read();
    const removed = data.comments.length;
    await this._write({ nextId: data.nextId, comments: [] });
    return removed;
  }

  async wait({ since = 0, timeoutMs = 60_000, pollMs = 200 } = {}) {
    const after = Number(since) || 0;
    const deadline = Date.now() + Math.max(0, timeoutMs);
    for (;;) {
      const { comments, lastId } = await this.list({ since: after, limit: 100 });
      if (comments.length) return { comments, lastId, timedOut: false };
      if (Date.now() >= deadline) return { comments: [], lastId, timedOut: true };
      await new Promise((resolve) => setTimeout(resolve, pollMs));
    }
  }
}
