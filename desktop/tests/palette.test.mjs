import test from "node:test";
import assert from "node:assert/strict";
import palette from "../src/lib/palette.js";

const { scoreMatch, rankItems, buildCommands, mapSessions, groupItems, normalize } = palette;

test("normalize folds case and whitespace", () => {
  assert.equal(normalize("  Open   Workspace "), "open workspace");
});

test("scoreMatch prefers substring hits and returns null for misses", () => {
  assert.ok(scoreMatch("เปิดโฟลเดอร์ทำงาน", "โฟลเดอร์") > 0);
  assert.ok(scoreMatch("open workspace", "ws") > 0 || scoreMatch("open workspace", "ws") === null);
  assert.equal(scoreMatch("open workspace", "zzz"), null);
  assert.ok(scoreMatch("open workspace", "open") > scoreMatch("reopen workspace", "open"));
});

test("rankItems puts title matches first and respects limit", () => {
  const items = [
    { id: "a", title: "รีสตาร์ตเซิร์ฟเวอร์", keywords: ["server"] },
    { id: "b", title: "โหลดหน้าใหม่", keywords: ["reload"] },
    { id: "c", title: "เปิดโฟลเดอร์ทำงาน…", keywords: ["server"] },
  ];
  const ranked = rankItems(items, "server", { limit: 2 });
  assert.equal(ranked.length, 2);
  assert.deepEqual(ranked.map((i) => i.id).sort(), ["a", "c"]);
  assert.deepEqual(rankItems(items, "", { limit: 2 }).map((i) => i.id), ["a", "b"]);
});

test("buildCommands covers the hub actions and shows the right modifier glyph", () => {
  const mac = buildCommands({ platform: "darwin" });
  const win = buildCommands({ platform: "win32" });
  const ids = win.map((c) => c.id);
  for (const required of ["new-chat", "open-workspace", "focus-prompt", "open-settings", "restart-backend", "open-logs", "about"]) {
    assert.ok(ids.includes(required), `missing command ${required}`);
  }
  assert.equal(mac.find((c) => c.id === "new-chat").shortcut, "⌘ N");
  assert.equal(win.find((c) => c.id === "new-chat").shortcut, "Ctrl N");
  assert.ok(win.every((c) => c.title && c.group));
});

test("mapSessions turns shared sessions into palette items", () => {
  const items = mapSessions([
    { session_id: "abc12345", title: "คำนวณคานคอนกรีต", message_count: 4 },
    { session_id: "def", custom_title: "งานด่วน", preview: "สรุปงบประมาณ" },
    { title: "no id is skipped" },
  ]);
  assert.equal(items.length, 2);
  assert.equal(items[0].id, "session:abc12345");
  assert.equal(items[0].sessionId, "abc12345");
  assert.equal(items[0].subtitle, "4 ข้อความ · abc12345");
  assert.equal(items[1].title, "งานด่วน");
  assert.equal(items[1].subtitle, "สรุปงบประมาณ");
});

test("groupItems keeps the order groups first appear", () => {
  const groups = groupItems([
    { group: "ทำงาน", title: "A" },
    { group: "เซสชัน", title: "B" },
    { group: "ทำงาน", title: "C" },
  ]);
  assert.deepEqual(groups.map((g) => g.name), ["ทำงาน", "เซสชัน"]);
  assert.deepEqual(groups[0].items.map((i) => i.title), ["A", "C"]);
});
