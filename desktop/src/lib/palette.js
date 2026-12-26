"use strict";

/** Normalise case and whitespace for Thai and Latin queries alike. */
function normalize(text) {
  return String(text || "").toLowerCase().replace(/\s+/g, " ").trim();
}

/**
 * Subsequence match with bonuses for word starts and contiguous runs.
 * Returns null when the query does not match at all.
 */
function scoreMatch(text, query) {
  const hay = normalize(text);
  const needle = normalize(query);
  if (!needle) return 0;
  if (hay.includes(needle)) return 100 - hay.indexOf(needle) + needle.length * 2;
  let score = 0;
  let cursor = 0;
  let streak = 0;
  for (const ch of needle) {
    if (ch === " ") continue;
    let idx = hay.indexOf(ch, cursor);
    if (idx < 0) return null;
    const wordStart = idx === 0 || /[\s/\-_.:]/.test(hay[idx - 1]);
    streak = idx === cursor ? streak + 1 : 0;
    score += 4 + streak * 2 + (wordStart ? 3 : 0) - Math.min(idx - cursor, 6);
    cursor = idx + 1;
  }
  return Math.max(1, score);
}

/**
 * Rank items by their searchable text. Each item is any object with title,
 * optional subtitle and keywords. Ties keep original order (stable).
 */
function rankItems(items, query, { limit = 12 } = {}) {
  const needle = normalize(query);
  const list = Array.isArray(items) ? items : [];
  if (!needle) return list.slice(0, limit);
  const scored = [];
  list.forEach((item, index) => {
    const haystack = [item.title, item.subtitle, ...(item.keywords || [])].filter(Boolean).join(" ");
    const score = scoreMatch(haystack, needle);
    if (score !== null) scored.push({ item, score, index });
  });
  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.slice(0, limit).map((s) => s.item);
}

/** Built-in actions shown in the ⌘K palette. Labels are Thai, matching the UI. */
function buildCommands({ platform = process.platform } = {}) {
  const mod = platform === "darwin" ? "⌘" : "Ctrl";
  return [
    { id: "new-chat", group: "ทำงาน", title: "แชทใหม่", subtitle: "เริ่มบทสนทนาว่างในหน้าต่างนี้", shortcut: `${mod} N`, keywords: ["new", "chat", "แชท"] },
    { id: "open-workspace", group: "ทำงาน", title: "เปิดโฟลเดอร์ทำงาน…", subtitle: "เลือกโฟลเดอร์ผ่านหน้าต่างระบบ", shortcut: `${mod} O`, keywords: ["workspace", "folder", "โฟลเดอร์", "เปิด"] },
    { id: "focus-prompt", group: "ทำงาน", title: "โฟกัสช่องพิมพ์", subtitle: "กลับไปพิมพ์คำสั่งต่อทันที", shortcut: `${mod} Shift K`, keywords: ["prompt", "input", "พิมพ์"] },
    { id: "open-settings", group: "ทำงาน", title: "เปิดการตั้งค่า", subtitle: "โมเดล เครื่องมือ ช่องทาง และสิทธิ์", keywords: ["settings", "ตั้งค่า"] },
    { id: "toggle-theme", group: "หน้าตา", title: "สลับธีมสว่าง/มืด", subtitle: "เปลี่ยนธีมของหน้าจอทำงาน", keywords: ["theme", "dark", "light", "ธีม"] },
    { id: "toggle-fullscreen", group: "หน้าตา", title: "เต็มหน้าจอ", subtitle: "ขยายพื้นที่ทำงานทั้งหน้าจอ", shortcut: platform === "darwin" ? "⌃⌘F" : "F11", keywords: ["fullscreen", "เต็มจอ"] },
    { id: "reload", group: "ระบบ", title: "โหลดหน้าใหม่", subtitle: "รีเฟรชหน้าจอโดยไม่ปิดเซิร์ฟเวอร์", shortcut: `${mod} R`, keywords: ["reload", "refresh", "รีเฟรช"] },
    { id: "restart-backend", group: "ระบบ", title: "รีสตาร์ตเซิร์ฟเวอร์", subtitle: "ปิดและเปิดเซิร์ฟเวอร์ในเครื่องใหม่", keywords: ["restart", "server", "backend", "เซิร์ฟเวอร์"] },
    { id: "connection-settings", group: "ระบบ", title: "ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์…", subtitle: "เปลี่ยนโหมด local/remote, URL และโทเค็น", keywords: ["connection", "remote", "server", "url", "token", "ระยะไกล", "เชื่อมต่อ"] },
    { id: "open-logs", group: "ระบบ", title: "เปิดโฟลเดอร์บันทึก", subtitle: "ดูไฟล์ log ของเซิร์ฟเวอร์", keywords: ["logs", "log", "บันทึก"] },
    { id: "new-session-window", group: "หน้าต่าง", title: "เปิดเซสชันนี้ในหน้าต่างใหม่", subtitle: "แยกงานปัจจุบันออกเป็นหน้าต่างงานต่างหาก", keywords: ["window", "new window", "หน้าต่าง"] },
    { id: "about", group: "ช่วยเหลือ", title: "เกี่ยวกับ NoneIT Agent", subtitle: "เวอร์ชันแอปและสถานะเซิร์ฟเวอร์", keywords: ["about", "version", "เกี่ยวกับ"] },
  ];
}

function mapSessions(sessions) {
  return (Array.isArray(sessions) ? sessions : []).map((s) => {
    const id = s.session_id || s.id;
    if (!id) return null;
    const title = s.custom_title || s.title || String(id).slice(0, 18);
    const count = s.message_count || 0;
    const preview = s.preview ? String(s.preview).slice(0, 80) : "";
    return {
      id: `session:${id}`,
      sessionId: id,
      group: "เซสชัน",
      title,
      subtitle: preview || `${count} ข้อความ · ${String(id).slice(0, 12)}`,
      keywords: [id, preview],
    };
  }).filter(Boolean);
}

/** Group ranked items preserving group order of first appearance. */
function groupItems(items) {
  const groups = [];
  const byName = new Map();
  for (const item of items) {
    const name = item.group || "อื่น ๆ";
    if (!byName.has(name)) {
      const group = { name, items: [] };
      byName.set(name, group);
      groups.push(group);
    }
    byName.get(name).items.push(item);
  }
  return groups;
}

module.exports = { normalize, scoreMatch, rankItems, buildCommands, mapSessions, groupItems };
