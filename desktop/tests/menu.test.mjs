import test from "node:test";
import assert from "node:assert/strict";
import menu from "../src/lib/menu.js";

const { buildMenuTemplate, groupWindowsByWorkspace, folderName } = menu;

const noop = () => {};
const actions = {
  command: noop,
  reload: noop,
  forceReload: noop,
  openWorkspace: noop,
  openDataFolder: noop,
  openLogsFolder: noop,
  restartBackend: noop,
  about: noop,
  quit: noop,
  focusWindow: noop,
};

function findItem(template, label) {
  for (const top of template) {
    if (top.label === label) return top;
    for (const child of top.submenu || []) {
      if (child.label === label) return child;
    }
  }
  return null;
}

test("Windows/Linux menu has the five expected top-level menus", () => {
  const { template } = buildMenuTemplate({ platform: "win32", actions });
  assert.deepEqual(template.map((m) => m.label), ["ไฟล์", "แก้ไข", "มุมมอง", "หน้าต่าง", "ช่วยเหลือ"]);
});

test("macOS adds the application menu first", () => {
  const { template } = buildMenuTemplate({ platform: "darwin", actions });
  assert.equal(template[0].label, "NoneIT Agent");
  assert.ok(template[0].submenu.some((item) => item.role === "quit"));
});

test("keyboard shortcuts are wired on every platform", () => {
  const { template } = buildMenuTemplate({ platform: "win32", actions });
  assert.equal(findItem(template, "ค้นหาทุกอย่าง…")?.accelerator, "CmdOrCtrl+K");
  assert.equal(findItem(template, "แชทใหม่")?.accelerator, "CmdOrCtrl+N");
  assert.equal(findItem(template, "เปิดโฟลเดอร์ทำงาน…")?.accelerator, "CmdOrCtrl+O");
  assert.equal(findItem(template, "โหลดหน้าใหม่")?.accelerator, "CmdOrCtrl+R");
  assert.ok(findItem(template, "ออก")?.accelerator === "CmdOrCtrl+Q");
});

test("menu actions call the matching handlers", () => {
  const calls = [];
  const spyActions = { ...actions, command: (c) => calls.push(["command", c]), openWorkspace: () => calls.push(["open"]) };
  const { template } = buildMenuTemplate({ platform: "linux", actions: spyActions });
  findItem(template, "ค้นหาทุกอย่าง…").click();
  findItem(template, "เปิดโฟลเดอร์ทำงาน…").click();
  assert.deepEqual(calls, [
    ["command", "palette"],
    ["open"],
  ]);
});

test("work windows are grouped under their workspace folder, main first", () => {
  assert.equal(folderName("/home/joe/project"), "project");
  assert.deepEqual(groupWindowsByWorkspace([
    { id: 1, title: "งาน A", workspace: "/w/alpha", isMain: false, sessionId: "a" },
    { id: 2, title: "หน้าต่างหลัก", workspace: "/w/alpha", isMain: true, sessionId: null },
    { id: 3, title: "งาน B", workspace: "/w/beta", isMain: false, sessionId: "b" },
  ]), [
    { workspace: "/w/alpha", label: "alpha", items: [
      { id: 2, title: "หน้าต่างหลัก", workspace: "/w/alpha", isMain: true, sessionId: null },
      { id: 1, title: "งาน A", workspace: "/w/alpha", isMain: false, sessionId: "a" },
    ] },
    { workspace: "/w/beta", label: "beta", items: [{ id: 3, title: "งาน B", workspace: "/w/beta", isMain: false, sessionId: "b" }] },
  ]);
});

test("the window menu lists open work windows and focuses them on click", () => {
  const focused = [];
  const { template } = buildMenuTemplate({
    platform: "win32",
    actions: { ...actions, focusWindow: (id) => focused.push(id) },
    windows: [{ id: 7, title: "งาน abc", workspace: "/w/alpha", isMain: false, active: false, sessionId: "abc" }],
  });
  const windowMenu = template.find((m) => m.label === "หน้าต่าง");
  const group = windowMenu.submenu.find((i) => i.label === "หน้าต่างงาน");
  const winItem = group.submenu.find((i) => i.label === "งาน abc");
  winItem.click();
  assert.deepEqual(focused, [7]);
});
