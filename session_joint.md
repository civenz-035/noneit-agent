# Session handoff — Personal Agent Runtime

> **กติกาการจัดโค้ด:** อ่าน `AGENTS.md` ก่อนเพิ่มฟีเจอร์ (1 ฟีเจอร์ = 1 โมดูล, ไฟล์ไม่เกิน ~600 บรรทัด, ห้ามทำ UI พัง)
> ไฟล์นี้คือจุดเริ่มงานของ session ใหม่ — อ่านแล้วทำงานต่อได้เลย ไม่ต้องเดา

<!-- HANDOFF:FACTS:START -->
> **อัปเดตล่าสุด:** 2026-12-19 05:51 · commit `b3b7bdb` (master)
> **ไฟล์ค้างแก้:** 8 · **commit ล่าสุด:** feat(workspace): Phase 5 QA hardening, Monaco editor & WebSocket terminal
> **tests:** 349 passed
<!-- HANDOFF:FACTS:END -->

## เปิด session ใหม่ ทำ 4 อย่างนี้ (60 วินาที)

```powershell
cd C:\Users\User\projects\personal-agent
python scripts/handoff.py --check      # block ตรงกับ commit ล่าสุดไหม
python -m pytest -q                    # baseline ต้องเขียว
./run.ps1                              # เปิด http://100.69.181.45:8000/ui/
```

1. ถ้า `--check` ฟ้อง stale → `git log --oneline -5` ดูว่ามีอะไรเปลี่ยนหลัง block
2. อ่านหัวข้อ **ต้องทำด่วน** ด้านล่าง แล้วเริ่มจากข้อ 1
3. ถ้าแก้ JS/CSS แล้วหน้าไม่เปลี่ยน → `Ctrl+F5` (static ถูก cache)
4. ถ้า `127.0.0.1:8000` ไม่ตอบ = ถูกต้อง เพราะ bind เฉพาะ Tailscale IP

## สถานะปัจจุบัน (เสร็จแล้ว)

- **Core:** M0–M16 ครบ — AgentLoop, tools, memory (short/long), skills, mesh, HITL approval, traces, lifecycle/cancel, streaming
- **ช่องทาง:** Web UI + Modular Channel Gateway (`app/channels/` + `ChannelRegistry`) — แยก route รายแพลตฟอร์ม (`channels_whatsapp.py`, `channels_baileys.py`) พร้อมรองรับ Discord / Telegram ต่อได้ทันที
- **Channel Policies:** `data/channel_policies.yaml` (`ChannelPolicyStore`, hot-reload) คุม `dm_policy` / `group_policy` / `guest_read_only` (non-owner จำกัดเฉพาะ `READ_ONLY` tools) + ตั้งค่าผ่าน `/policy` ได้
- **Slash Commands:** `app/commands/` (`CommandRegistry`, Single Source of Truth ทั้ง Web UI และทุก Channel) — คำสั่งระบบ (`/help <หมวดหมู่>`, `/status`, `/clear`, `/approve`, `/reject`, `/policy`) + workflow templates ใน `data/commands/*.md` (`git-update.md`, `handoffs.md`)
- **WhatsApp Gateway:** Node.js gateway (`whatsapp-gateway/`) รันบน dice-lab ด้วย systemd, Auto-start เมื่อ boot, เบอร์ 66918758443, ส่ง `typing...` ระหว่างรอตอบ, รองรับ `GATEWAY_TOKEN` / `BAILEYS_GATEWAY_TOKEN`
- **Persona:** `SOUL.md` + `AGENTS.md` ใน `data/prompts/` แก้จาก UI ได้ (hot reload, เพดาน 8,000 ตัวอักษร) และเชื่อมเข้า `ChannelGateway` แล้ว
- **UI:** ธีมเทา OpenCode, ไม่มี page scroll, stream token, markdown, approval drawer, composer มี `+` แนบไฟล์ workspace + model picker, prompt editor, หน้าสถานะ WhatsApp / QR & ทดสอบส่งใน Settings (`web/js/channels.js`)
- **UI redesign สไตล์ ML AI Code (commit `3617802`):** token สี/ระยะ/ตัวอักษร + ธีมสว่าง `:root[data-theme="light"]` (`web/css/app.css`) สลับด้วยปุ่ม `#theme-toggle` ในเมนู Settings จำค่าใน `par_ui_prefs.theme` (`web/js/theme.js`); แยก CSS เป็น `web/css/chat.css` / `web/css/composer.css` / `web/css/sidebar.css`; chat bubble ผู้ใช้ชิดขวา + brand mark SVG + tool log เป็น chip มีจุดสถานะ (`web/js/stream.js`); composer pill sync `has-text`=`is-busy` (`web/js/composer.js`); sidebar จัดกลุ่มตามวัน + ค้นหา (`web/js/sessions.js`); welcome การ์ด (`web/index.html`)
- **i18n — Thai/English (commit `9741f66`):** Language selector ใน Settings dropdown, แปล ≈290 strings, Thai = source keys → Thai fallback, persistent in `par_ui_prefs.lang` (`web/js/i18n.js`, `web/js/locales/en.js`); ทุก module เรียก `t()`, re-render on `par:langchange` — `node --check` ผ่าน, browser QA 1280/390 ผ่าน console 0, deploy ขึ้น dice-lab แล้ว
- **Files panel + เปิดโฟลเดอร์เป็น workspace:** แถบแท็บกลาง (แชท/ไฟล์) + แผง `ไฟล์` ด้านขวา (`web/js/files.js`) — ค้นหา, file tree, viewer (.md เรนเดอร์ / อื่น raw) พร้อมสลับ `Rendered / Raw`, แสดงจำนวนบรรทัด+ขนาดไฟล์, ปุ่มขยายแผง `⤢`; ปุ่ม `+` มี "เปิดโฟลเดอร์เป็น workspace…" (browse ทั้งเครื่อง, ตั้ง `WORKSPACE_ROOT` ผ่าน `POST /api/agent/workspace/root` ไม่ต้อง restart) และ "เปิดไฟล์…" แนบเป็น context; เพิ่มปุ่ม ■ หยุด run + คัดลอกโค้ด + markdown headings (`web/js/app.js`, `web/js/stream.js`, `web/js/core.js`)
- **Login:** หน้าใส่ token + HttpOnly cookie (`web/js/auth.js`, `app/api/routes/auth.py`, `scripts/setup_auth.py`) — ตรวจ flow login ที่ 127.0.0.1 แล้ว; dice-lab ยังไม่ได้ตั้ง `PAR_API_TOKEN`
- **ความจำฝั่ง UI:** เปิดกลับมาที่ session ล่าสุด + จำ model / step / mesh / sidebar (`localStorage`)
- **Eval harness:** `app/evals/` + `scripts/eval_run.py` + `evals/smoke.yaml` (24 เคส) — รายงาน pass rate / latency / tokens ต่อเคส
- **Web tools:** `web_search` + `fetch_page` (`app/tools/builtin/web_tools.py`) — Brave Search อัตโนมัติ, fallback DuckDuckGo
- **Hybrid memory:** `app/memory/hybrid.py` (RRF 0.6 keyword / 0.4 embedding)
- **Cost guard:** `app/observability/cost.py` — ledger รายวัน, 429 ถ้าเกินงบ
- **Scheduler:** `app/scheduler/` — cron/interval jobs + one-shot, slot กันรันซ้ำ
- **`/remind` + drawer Scheduled:** `app/commands/remind.py` (`/remind in 30m`, `HH:MM`, `tomorrow`, `list`, `cancel`) สร้าง one-shot job ส่งกลับ WhatsApp
- **Traces UI:** drawer `web/js/traces.js`
- **Process bridge:** `app/tools/process_bridge.py` — แก้ `WinError 5` บน Windows
- **Thinking mode:** `THINKING_MODE` (off/low/medium/high) → `reasoning_effort`; `/thinking` ตั้งราย session
- **ตั้งค่าจากแชท:** `/settings`, `/set KEY value|reset` เขียนไฟล์ `data/settings.json`
- **Slash menu ในกล่องพิมพ์:** `web/js/composer.js` — พิมพ์ `/` แล้วกรอง/เลือก
- **Voice chat (แก้ล่าสุด `a06df1a`):** `web/js/voice.js` — STT/TTS + Live mode + Wake Word (`cupid`/`คิวปิด`); แก้บั๊ก recognition เก่าส่ง `onend/onerror` ย้อนหลังมาฆ่า session ใหม่ (กดไมค์เด้งกลับ standby, Live วนรีสตาร์ท, wake ไม่ตื่น), wake ฟื้นหลัง abort/network error และเริ่มใหม่เมื่อคลิกแรกหลัง reload, จับคำเรียกทนช่องว่าง/ครับ, กดไมค์ตอน THINKING = ยกเลิก run แล้วฟังใหม่; **เสียงตอบอ่านเฉพาะ client ที่เริ่ม turn** (`turn_started.client_id` → `voice.setTurnOwner`) แท็บ/มือถืออื่นเงียบ; `app/voice/` — server STT/TTS + WhatsApp voice note, เปลี่ยน `dice-lab` เป็น `VOICE_TTS_PROVIDER=edge` (เสียง male/female จริง, gTTS fallback อัตโนมัติ)
- **Shared runtime + CLI `par` + Web UI multi-client sync:** `/api/shared/*` (`app/api/routes/shared_sessions.py`), in-memory event broker (`app/core/event_broker.py`, replay 500 events), session coordinator 1 turn/session → `409 session_busy` (`app/core/session_coordinator.py`), shared turn runner incl. approval resume (`app/core/shared_turn.py`), channel turns ผ่าน coordinator (`app/channels/base.py`), CLI `python -m par` (`par/`, shim `scripts/par.py`) — REPL/send/sessions/status, `--resume`, `/approve` `/cancel`, SSE reconnect; Web UI ใช้ `web/js/sync.js` + `web/js/stream.js` (per-tab `client_id`, idempotent `message_id`, approval ผ่าน shared API); docs `docs/_docs/SHARED_API.md`; tests `tests/test_shared_sessions.py`, `tests/test_par_cli.py` — full suite 303 passed (Windows); QA Chrome จริงผ่าน (2 แท็บ sync user/assistant ข้ามแท็บ, approval ทำในแท็บ B รันต่อทั้งสองแท็บ, console 0, network fail 0), live smoke + `par status/send` ผ่าน
- **CLI `par` layout A+B (deploy แล้ว):** `par/renderer.py` — gutter `you`/`agent` ห้อย indent, tool row วาด in place `│ ✓ calculator … 0.1s`, approval card, footer `✓ done · id · steps · tok · time`; status bar บน TTY (`◌ working 0:04 · step 2/8 · model · tok/s`, `● web is streaming`, `⚠ approval needed`, `● ready`) และหายไปเมื่อ pipe/`CI`/`NO_COLOR` (เหลือ ASCII inline); `par/repl.py` — prompt รอ turn จบ, Ctrl+C cancel+รอ, `/approve` รอ resumed turn; `par/cli.py` — `--style auto|inline|status` (env `PAR_STYLE`), default auto = status บน TTY; แพ็กเกจติดตั้งหลายเครื่อง (`926b2a2`); tests `tests/test_par_cli.py` — 307 passed
- **UI Proposals เฟส 1–3 (deploy แล้ว `6b96feb`):** tool `propose_ui_variants` (`app/tools/builtin/ui_proposals.py`, `risk=READ_ONLY`) เก็บ 2–3 variant (`id`/`title`/`description`/`code_content`) ใน `UIProposalStore` แบบ in-memory (`app/memory/ui_proposals.py`); API `app/api/routes/ui_proposals.py` — `POST /api/agent/ui/propose` (201), `GET /api/agent/ui/propose` (คืน proposal หรือ `null`), `DELETE /api/agent/ui/propose`, `POST /api/agent/ui/confirm` (ADMIN, เขียนไฟล์ atomic + backup `.backups/ui-proposals/<name>.<ts>.bak` ก่อน overwrite, guard path traversal 400 / `data/prompts` 403 / ไม่มี proposal หรือ variant 404); UI drawer `#preview-drawer` (`web/js/preview.js`, poll ทุก 2 วิ, auto-open เมื่อมี proposal ใหม่, การ์ดเลือก variant, iframe `srcdoc` + `sandbox="allow-scripts"`, feedback ส่งเข้า chat, ปุ่ม "ยืนยัน & ใช้งาน" + toast); ตรวจใน Chrome จริงผ่านทั้ง 1280/390 และ live proposal flow (`console 0`, `network fail 0`); tests `tests/test_ui_proposals.py`
- **แผงทำงานด้านขวาแบบ OpenCode (commit `82c1285`):** split pane desktop ≥900px — ลากขอบปรับความกว้าง + ดับเบิลคลิก/Range keys, แท็บ Preview/Files/Approvals + ปุ่ม `+` (มี Browser/Terminal เป็น placeholder), จำค่าใน `par_workspace_v1` (`web/js/workspace.js`, `web/css/workspace.css`, `web/index.html`); drawer เดิมถูก dock เข้าแท็บบน desktop, มือถือ <900px ยังเป็น drawer เต็มจอเหมือนเดิม; ผูกกับ body classes ผ่าน `MutationObserver` โดยไม่แก้ `core.js`
- **แท็บรีวิว UI (commit `7bb4ae1`):** `web/js/review.js` + `web/css/review.css` — ชี้เมาส์เห็น highlight + ชื่อ element, คลิกเปิด popover เขียนคอมเมนต์แล้วส่งเข้าแชทผ่าน `PARApp.submitPrompt` อัตโนมัติ, เก็บรายการคอมเมนต์ในแท็บ, โหมดตรวจสอบเปิดอัตโนมัติเมื่อเข้าแท็บ (ข้าม `.view-tabs` และแผงขวา)
- **Deploy:** `dice-lab` (LightSail) รันด้วย systemd — deploy ล่าสุด `4b64dc0` (`337 passed` ทั้ง Windows และ Linux, `personal-agent.service` `active`, `/api/health` 200 ok); browser QA console 0, network fail 0

## Workspace UI Upgrade — Phase 1 (เสร็จแล้ว)

สเปกเต็มอยู่ที่ `docs/prompts/workspace-ui-upgrade.md` — ทำเฉพาะ Phase 1 (แท็บหลายแท็บ + `Open file` tree หลายระดับ) ยังไม่ทำ Phase 2/3

**Tab Registry API (`window.PARWorkspace`, `web/js/workspace.js`)**
- `open(id)` / `closeTab(id)` / `close()` / `setCollapsed(bool)` / `getState()` → `{ width, open, active, tabs }`
- `registerLifecycle(id, { onMount, onActivate, onDestroy })` → คืนฟังก์ชัน unregister; เรียกตอนเปิดแท็บครั้งแรก / ทุกครั้งที่ activate / ตอนปิดแท็บ (Phase 2–3 ใช้ cleanup iframe, ResizeObserver, listener)
- event `par:workspace-tab` บน `document` (`detail: { id, event: "mount" | "activate" | "destroy" }`)
- `+` menu: `Review` (`CTRL ALT R`), `Browser` (`CTRL ALT B`), `Terminal` (`CTRL ALT T`), `Open file` (`CTRL ALT P`); shortcut ถูกข้ามเมื่อโฟกัสอยู่ใน input/textarea/contenteditable; ปิดแท็บด้วย middle-click ได้; ปุ่มยุบแผง `#workspace-collapse` ท้ายแท็บบาร์
- แท็บ `files` เปลี่ยนชื่อเป็น `Open file` (id เดิม `files`, panel `#workspace-panel-files`)

**File Tree / Search endpoints (`app/api/routes/workspace.py`, `app/api/routes/workspace_search.py`)**
- `GET /api/agent/workspace/tree?path=<dir>` — children ของโฟลเดอร์เดียว (lazy load ทีละชั้น, dirs ก่อนแล้ว files, sandbox ใน `WORKSPACE_ROOT`; `..`/absolute/symlink ออกนอกได้ 400)
- `GET /api/agent/workspace/file?path=<file>` — ตอนนี้คืน `is_binary` (NUL/UTF-8 ไม่ผ่าน → `content=""`), `truncated` ที่ 64KB
- `GET /api/agent/workspace/search?query=<substr>` (ใหม่, READER) — ค้นชื่อไฟล์แบบ recursive, skip `.git/.venv/venv/node_modules/__pycache__/.pytest_cache/.ruff_cache`, cap depth 10 / 5,000 entries / 200 results → `{ root, matches: [{ path, name, type }], limit_hit }`

**UI (`web/js/files.js`, `web/css/workspace.css`, `web/index.html`)**
- Split view: ซ้าย `#files-explorer` (ชื่อ root, `Filter files`, tree พับ/กางได้ไม่จำกัดชั้น + indent guide, lazy load, ไอคอน `$_`/`</>`/`M↓`/`{}`, keyboard `ArrowUp/Down/Right/Left/Enter`) — ขวา `#files-viewer` (empty state `Open file` / `Select a file to open`, viewer มีเลขบรรทัด, fallback binary/ตัด 64KB)
- `Filter files` ยิง `/search` (debounce 180ms), ล้างแล้วคืน expanded state เดิม; คลิกผลค้นหา → expand ไปยังไฟล์/โฟลเดอร์นั้น
- container query: แผงแคบ ≤470px สลับ explorer ↔ viewer ด้วยคลาส `.is-viewing`; มือถือ `<900px` เป็น full-screen fixed
- เทสต์: `tests/test_workspace_tree.py` (binary flag, search + skip heavy dirs, encoded traversal 400)

## Workspace UI Upgrade — Phase 2 (เสร็จแล้ว)

**Backend (`app/api/routes/workspace_preview.py`, ลงทะเบียนใน `app/main.py`)**
- `GET /api/agent/workspace/preview/discover` (READER) — 3 tier: (1) server ที่รันอยู่ (registry `data/preview_registry.json` + สแกนพอร์ต listening เทียบ cwd ผ่าน `/proc` บน Linux; Windows ใช้ registry เท่านั้น), (2) static `index.html` ใน `.`/`web/`/`public/`/`dist/`/`build/`/`site/`/`docs` ลึก ≤3 ข้าม source `.tsx/.vue/.jsx` ที่ยังไม่ build, (3) โปรเจกต์ที่ยังไม่รัน (`package.json` dev/start, `FastAPI`/`Flask` ใน `main.py|app.py|server.py`)
- `GET /api/agent/workspace/preview-static/<path>` (READER, cookie auth) — เสิร์ฟไฟล์ static ใน workspace แบบกัน traversal
- `POST /api/agent/workspace/preview/autostart` (ADMIN) — จำ opt-in ใน `data/preview_autostart.json` ต่อ workspace root; `POST /api/agent/workspace/preview/start` (ADMIN) — รันคำสั่ง Tier 3 บนพอร์ตว่าง รอ ≤20s แล้วคืน URL

**UI (`web/js/preview_app.js`, CSS ใน `web/css/workspace.css`, markup `#preview-app` ใน `web/index.html`)**
- แถบควบคุม: globe + ชื่อแอป, ปุ่ม inspect (ส่ง event `par:preview-inspect` + `getViewportTransformState()` สำหรับ Phase 3), เต็มจอ (`body.preview-app-fullscreen`), สลับ Mobile 390×844 / Tablet 820×1180 / Desktop 100%, reload
- iframe จริงปรับขนาดตามอุปกรณ์ + `ResizeObserver` ย่อด้วย `transform: scale()` ให้พอดี; เรียก discover ตอน init และเมื่อ `par:workspaceroot` (ยิงจาก `files.js` เมื่อเปลี่ยน workspace)
- เทสต์: `tests/test_workspace_preview.py` + `tests/test_workspace_tree.py` → 14 passed; `node --check` ผ่านทุกไฟล์ JS ที่แก้; ยังไม่มี browser QA (ดู **ต้องทำด่วน** ข้อ 1)

## Workspace UI Upgrade — Phase 3 & Phase 4 QA (เสร็จแล้ว + deploy dice-lab)

**Backend (`app/api/routes/workspace_browser.py`, ลงทะเบียนใน `app/main.py`)**
- `GET /api/agent/workspace/browser/proxy?url=` (READER) — proxy localhost เท่านั้น (`127.0.0.1`/`localhost`/`::1`), ห้าม credentials, เฉพาะพอร์ต workspace ที่รันอยู่/พอร์ตแอป, ตรวจ redirect ซ้ำ ≤3 hops, cap 8MB, ตัด CSP meta + `X-Frame-Options`, ฉีด `<base href>` ให้หน้า loopback เป็น same-origin กับ inspector

**UI (`web/js/inspector.js`, `web/js/browser.js`, `web/js/preview_app.js`, `web/js/composer.js`, `web/css/inspector.css`, `web/css/workspace.css`, `web/css/composer.css`, `web/index.html`, `web/js/locales/en.js`)**
- Shared inspector (`window.PARInspector`): hover highlight + การ์ด (selector, ขนาด, Color + hex, Font, Padding, ACCESSIBILITY Name/Role/Keyboard-focusable), scale-aware overlay, touch two-step tap, click capture, popover คอมเมนต์ (Enter/✓), Escape ออก; provider `preview` + `browser`
- Browser tab (`window.PARBrowser`): URL bar, back/forward/reload, device switcher, inspect toggle, open external, proxy routing, link/GET-form interception, default URL จาก preview discover (fallback `/ui/`)
- Composer: `PARComposer.attachUiElement()` → chip แบบถอดได้ (selector + device) และ JSON context ใน `getWorkspaceContext()` ส่งไปกับ prompt
- Preview inspect button ใช้ `PARInspector` ตัวเดียวกัน; `web/js/workspace.js` เปลี่ยนแท็บ `browser` เป็น `kind: "panel"`
- ตรวจแล้ว: `node --check`, `ruff check`, **Browser QA จริงผ่าน** (`0` console errors, `0` failed requests, scale-aware overlay บน Tablet `0.3178x`, click capture, comment-to-chat chip, `Escape` isolation), `tests/test_workspace_browser.py` (9 SSRF/proxy tests) + `pytest` **332 passed** (Windows & `dice-lab`), deploy `dice-lab` (`/api/health` 200 ok)

## Enabled-tools bugfix (เสริมเมื่อ 2026-12-19, commit `b98582b`)

- **อาการ:** agent หา tool `open_preview` ไม่เจอตอน runtime — ที่จริง tool ลงทะเบียนครบทุก entrypoint แต่ frontend ส่ง `enabled_tools` (allow-list เก่าจาก checkbox) ทุก turn ทำให้ `_resolve_allowed_tools` (`app/api/routes/agent_shared.py`) ตัด tool ที่เกิดทีหลังออกจาก schema
- **แก้แล้ว:** filtering เป็น deny-list — request มี field ใหม่ `disabled_tools`; legacy `enabled_tools` ยัง validate ชื่อ unknown แต่ไม่จำกัด schema อีกต่อไป; UI (`web/js/app.js`, `web/js/settings.js`) ส่ง `disabled_tools: uncheckedToolNames()`; `DEFAULT_SYSTEM_PROMPT` บอกพารามิเตอร์ `open_preview` ชัดเจน
- **Regression test:** `tests/test_m7_web_ui.py::test_legacy_enabled_tools_list_cannot_hide_new_builtins` — `pytest` 337 passed

## บริการที่รันอยู่

| เครื่อง | URL | โหมด |
|---|---|---|
| `window` (Windows) | <http://100.69.181.45:8000/ui/> | dev, uvicorn `--reload` ผ่าน `run.ps1` |
| `dice-lab` (LightSail) | <http://100.119.5.0:8000/ui/> | production, `personal-agent.service` (systemd) |

## ต้องทำด่วน (ทำก่อนฟีเจอร์ใหม่)

1. **ตรวจสถานะ Auth บน `dice-lab` (`app/api/routes/auth.py`)** — เช็ก `/api/auth/status` ว่า `PAR_API_TOKEN` ทำงานตามต้องการหลัง deploy
2. **ตรวจ Browser UI ซ้ำ (Monaco Editor + Terminal + Mobile `#view-tab-more`)** — รอบนี้ browser subagent ติด `RESOURCE_EXHAUSTED (429)` หลังผ่าน `pytest` 345 passed และ `ruff check app` แล้ว

## ปัญหา / ข้อจำกัดที่รู้อยู่

- **Baseline tests:** `345 passed` (Windows) — `tests/conftest.py` ล้าง `PAR_API_TOKEN`/`PAR_READONLY_TOKEN` อัตโนมัติระหว่างเทสต์; `ruff check app` clean
- **Phase 2 Preview (`app/api/routes/workspace_preview.py`, `web/js/preview_app.js`):** discover tier 1 (server รันอยู่) บน Windows ใช้ registry `data/preview_registry.json` เท่านั้น (สแกน `/proc` มีเฉพาะ Linux); `getViewportTransformState()` คืน `{ device, deviceWidth, deviceHeight, scale, inspect, fullscreen, viewportRect, frameRect }`; `BLOCKED_PORTS = {4098}` กัน proxy/preview ชน internal model proxy
- **Workspace pane / Review / Editor / Terminal:** split pane ทำงานเฉพาะ desktop ≥900px (มือถือใช้ drawer เดิม + `#view-tab-more`); Browser, Code Editor (`web/js/editor.js`, Monaco + textarea fallback), และ Interactive Web Terminal (`web/js/terminal.js`, `app/api/routes/workspace_terminal.py` WebSocket PTY/pipes) เชื่อมต่อแล้ว; inspector ตรวจได้เฉพาะหน้า same-origin หรือ localhost ที่ผ่าน proxy (บล็อกพอร์ต `4098` และ metadata IP `169.254.169.254`); ค่า layout เก็บใน `localStorage` key `par_workspace_v1` (version 2)
- **i18n:** เพิ่มคีย์ใหม่ต้องลง `web/js/locales/en.js` ทุกครั้ง ไม่งั้น `tests/test_i18n_ui.py` fail
- **UI Proposals:** built-in `UIProposalStore` อยู่ใน memory ของ process เดียว (หายเมื่อ restart, multi-worker ไม่ได้); preview iframe ใช้ `srcdoc` + `sandbox="allow-scripts"` (ไม่มี `allow-same-origin` — รัน JS ของ variant ได้แต่แยก origin); ปุ่มยืนยันเขียนไฟล์จริงและ backup ลง `.backups/ui-proposals/` (runtime data — อย่า commit)
- **ห้ามรัน dev server บนพอร์ต `9001` และห้าม commit `*.log`:** พอร์ต `9001` ถูก Chrome DevTools / browser tool ยิง probe `GET /json/version` และ `GET /json/list` ตลอดเวลา ถ้ารัน `uvicorn` บนพอร์ต `9001` จะพ่น `404 Not Found` เต็ม log (เคยพุ่งเป็นแสนบรรทัดใน `server9001.log`) — ให้ใช้พอร์ต `8000` หรือ `8137` เสมอ และ `.gitignore` ignore `*.log` แล้ว
- **Untracked ที่ห้าม commit:** `docs/prompts/*.png`, `docs/ui-design-tool/`, `skills/session-summary/`, `skills/verify-and-deploy/`, `qa_cli_tmp2.txt` (ไฟล์ภาพ/ของ process อื่น) — ไม่ใช่ source ของ session นี้
- **Shared runtime:** event buffer + active-turn state อยู่ใน memory ของ process เดียว — ต้องรัน uvicorn worker เดียว (multi-worker ต้องใช้ bus ภายนอก); deploy ขึ้น dice-lab แล้ว (`abb2e43`, unit รัน worker เดียว) — CLI เรียกได้ด้วย `.venv/bin/python -m par --url http://100.119.5.0:8000`; Web UI sync ตรวจใน Chrome จริงผ่าน (2 แท็บ + approval ข้ามแท็บ)
- **Files viewer/editor:** อ่านได้สูงสุด 64KB, แก้ไข/บันทึกผ่าน `PUT /api/agent/workspace/file` (จำกัด 2 MB, กัน traversal/binary, คืน `409` เมื่อ `expected_mtime` ไม่ตรง); `Filter files` เรียก `/api/agent/workspace/search` แบบ recursive (ข้าม `.git/.venv/node_modules/...`, depth 10 / 5,000 entries / 200 results)
- **i18n:** Thai = source keys, บาง string dynamic (Voice state labels) อาจยังไม่มี mapping ครบ — ตรวจดูเบราว์เซอร์จริงแล้ว fix
- **ปุ่มคัดลอก (`navigator.clipboard`):** บน `http://<tailscale-ip>:8000` อาจบล็อก (secure context) — มี fallback
- **Brave Search:** ต้องมี `BRAVE_SEARCH_API_KEY` บนเครื่องนั้น ไม่งั้น fallback DuckDuckGo
- **WhatsApp Baileys 401:** Session ถูก revoke → ต้องสแกน QR ใหม่
- **Proxy:** `http://100.119.5.0:4098` ไม่มี auth — อย่า expose นอก tailnet
- **Model hallucination:** `deepseek.v3.1` บางครั้งอ้างสร้างไฟล์โดยไม่เรียก tool → เช็ค worklog มี `tool_call` จริงไหม
- **Data isolation:** `data/sessions.db`, `data/prompts/`, `localStorage` ต่อเครื่อง ไม่ sync
- **Python 3.9.13:** ใช้ `Optional[...]` ไม่ใช้ `X | None`
- **Static cache:** แก้ JS/CSS แล้ว `Ctrl+F5`
- **Picker:** browse API ไม่ใช่ native dialog — พิมพ์พาธหรือเลื่อยลง
- **Voice browser API:** STT = Web Speech API (Chrome/Edge), TTS = `speechSynthesis` — ผูกกับ OS; Chrome อาจ block บน non-secure origin → ลอง `localhost:8137`
- **Voice Phase 3 server:** ต้องมี AWS credentials + S3 bucket (`transcribe`) หรือ internet (`edge-tts`)

## ไอเดียต่อยอด (session ถัดไป — ต่อจาก UI สไตล์ ML AI Code)

1. **Files viewer: Download / PDF / Edit** — ปุ่ม Download (บันทึกไฟล์จาก `/api/agent/workspace/file`), Export/Print PDF (`@media print`), โหมด Edit + `PUT /api/agent/workspace/file` (จำกัดขนาด, ห้ามเขียน `data/prompts/`, ต้องมี approval หรือ ADMIN) — `web/js/files.js`, `web/index.html`, `web/css/app.css`, `app/api/routes/workspace.py`
2. **ต่อ Terminal ในแผงขวา** — เปลี่ยน placeholder ใน `#workspace-panel-terminal` (`web/index.html`, `web/js/workspace.js`) ให้ทำงานจริงผ่าน approval
3. **Search ทั้ง workspace แบบ recursive + auto-refresh** — endpoint `/api/agent/workspace/search?q=` (ข้าม `.git`, `node_modules`, จำกัดจำนวนผล) และแจ้งเตือน/รีเฟรชเมื่อไฟล์ในโฟลเดอร์เปลี่ยน — `app/api/routes/workspace.py`, `web/js/files.js`
4. **Draft persistence + rename session + export แชท (JSON/MD)**
5. **Composer: drag & drop ไฟล์เข้ากล่องพิมพ์** (เลือกไฟล์จาก workspace เสร็จแล้วผ่านแผงไฟล์ / ปุ่ม +)
6. **หน้า Settings: จัดการ token, ดู path/DB, health ของ proxy**
7. **Auth แบบจริงจัง (ถ้าจะเปิดนอก tailnet)** — cookie login มีแล้ว แต่ต้องตั้ง `PAR_API_TOKEN` บน dice-lab
8. **เพิ่ม Discord / Telegram adapter ใน `app/channels/`** (โครงสร้าง `ChannelRegistry` + `ChannelPolicyStore` พร้อมแล้ว)

## Backlog (เรียงตามลำดับที่ควรทำ)

1. Draft persistence + rename session + export แชท (JSON/MD)
2. Composer: drag & drop ไฟล์เข้ากล่องพิมพ์ (เลือกไฟล์จาก workspace เสร็จแล้วผ่านแผงไฟล์ / ปุ่ม +)
3. หน้า Settings: จัดการ token, ดู path/DB, health ของ proxy
4. Auth แบบจริงจัง (ถ้าจะเปิดนอก tailnet)
5. เพิ่ม Discord / Telegram adapter ใน `app/channels/` (โครงสร้าง `ChannelRegistry` + `ChannelPolicyStore` พร้อมแล้ว)

## แผนที่ไฟล์สำคัญ

| ไฟล์ | หน้าที่ |
|---|---|
| `app/core/agent.py` | `AgentLoop`: run / run_stream / resume, streaming, security gate |
| `app/core/prompt_files.py` | โหลด/เขียน `SOUL.md`, `AGENTS.md`, เพดานขนาด, hot reload |
| `app/core/lifecycle.py` | `RunManager` (track/cancel run) |
| `app/api/routes/agent.py` | HTTP + SSE ทั้งหมด (ใหญ่ — รอแยก) |
| `app/providers/bedrock_mantle.py` | `complete`, `complete_stream`, `list_models` |
| `app/memory/` | short-term (`store.py`), long-term (`long_term.py`), context (`context.py`) |
| `app/tools/builtin/` | file / shell / calculator / time / memory / skill tools |
| `app/security/` | auth (RBAC), policy (risk), approvals (SQLite) |
| `web/index.html`, `web/css/app.css`, `web/js/app.js`, `web/js/composer.js` | UI static (ไม่มี build/CDN) · composer.js = model picker + แนบไฟล์ |
| `web/js/workspace.js`, `web/css/workspace.css` | แผงทำงานด้านขวา desktop — แท็บ, resizer, เมนู `+` |
| `web/js/review.js`, `web/css/review.css` | แท็บรีวิว UI — inspect element + ส่งคอมเมนต์เข้าแชท |
| `deploy/` | `personal-agent.service` + `deploy_lightsail.sh` |
| `scripts/handoff.py` | อัปเดต block สถานะในไฟล์นี้ |
| `AGENTS.md` | กติกาการจัดโค้ด + invariants |

## UI invariants (ห้ามทำพัง)

- หน้าเว็บไม่ scroll (`100dvh`) — scroll เฉพาะ `#chat`
- `autoFollow`: ผู้ใช้เลื่อนขึ้นแล้วห้ามกระตุกกลับ
- ข้อความ stream ผ่าน `requestAnimationFrame` + caret
- ไม่มี framework / bundler / CDN
- เมนูใหม่ให้อยู่ใน Settings หรือ sidebar ไม่เพิ่มปุ่มบน top bar

## Workflow

- **แก้โค้ด:** วิเคราะห์ → แก้ → รัน pytest → เช็คในเบราว์เซอร์จริง (console error = 0)
- **Tests:** `python -m pytest -q` ต้องเขียวทั้ง Windows และ dice-lab
- **Deploy:** `ssh dice-lab 'cd /home/ubuntu/personal-agent && ./deploy/deploy_lightsail.sh'`
- **ปิด session:** ดูหัวข้อถัดไป (ห้ามข้าม)

## ปิด session (Session Summary) — 3 นาที

พิมพ์ **`/session-summary`** ใน OpenCode (หรือทำมือตามลำดับนี้):

1. `python scripts/handoff.py --write --tests` → อัปเดต block วัน/commit/จำนวน test
2. แก้ 3 หัวข้อเฉพาะเมื่อมีอะไรเปลี่ยน: **สถานะปัจจุบัน**, **ปัญหา/ข้อจำกัด**, **ต้องทำด่วน**
3. `git add -A && git commit -m "..." && git push`
4. ถ้าทิ้งงานค้าง: จดไว้ใน **ต้องทำด่วน** พร้อม path ไฟล์ที่แตะ

> เป้าหมาย: session ใหม่เปิดมาแล้วทำงานต่อได้ทันที โดยไม่ต้องถามพี่โจว่า "เมื่อวานทำถึงไหน"

## Changelog (ใหม่ → เก่า)

- `HEAD` `qa(workspace)`: Phase 5 Unified QA & Security hardening — เพิ่ม `mtime`/`expected_mtime` + HTTP `409` conflict guard ใน `GET/PUT /api/agent/workspace/file` และ `web/js/files.js`, กัน resize payload ผิดรูปใน `app/api/routes/workspace_terminal.py`, บล็อกพอร์ต `4098` และ metadata IP (`169.254.169.254`) ใน `app/api/routes/workspace_browser.py` & `workspace_preview.py`, อัปเดต `.gitignore` (`.backups/`, `qa_cli_tmp*.txt`) และลบ `qa_cli_tmp2.txt`, เพิ่ม unit tests ใน `tests/test_workspace_files.py` & `tests/test_workspace_browser.py` — `345 passed`, `ruff check app` clean, `node --check` ผ่าน
- `b98582b` `fix(tools)`: tool filtering เป็น deny-list (`disabled_tools` ใน `AgentRunRequest` ทุก route) — legacy `enabled_tools` allow-list ไม่ตัด builtin ใหม่ (`open_preview`) ออกจาก LLM schema อีก; UI ส่ง `uncheckedToolNames()`; `DEFAULT_SYSTEM_PROMPT` ระบุพารามิเตอร์ `open_preview`; regression test ใน `tests/test_m7_web_ui.py` — `337 passed`
- `cbdbd8a` `test`: แยก `APPROVAL_MODE` และ `SETTINGS_STORE_PATH` ใน `tests/conftest.py` ไม่ให้ `data/settings.json` บนเซิร์ฟเวอร์ (`APPROVAL_MODE=autopilot`) รั่วเข้า test suite — `336 passed` ทั้ง Windows และ `dice-lab`
- `eb58881` `feat(ui,security)`: เปลี่ยนเมนู Settings เป็น Modal แยก 4 Tab (`ทั่วไป`, `เอเจนต์`, `ความปลอดภัย`, `เสียงและช่องทาง`) พร้อมการ์ดเลือกโหมด `ask` / `auto_write` / `⚡ Auto-pilot / Turbo` (`web/css/settings.css`, `web/index.html`, `web/js/{settings,app,core,channels,scheduler,traces}.js`, `web/js/locales/en.js`) — browser QA desktop + mobile (`390×844`) 0 errors, `336 passed`, deploy `dice-lab` (`/api/health` ok)
- `d8363a9` fix(ui): แก้ `.topbar` ใน `web/css/app.css` (`grid-template-columns: minmax(0, 1fr) auto minmax(max-content, 1fr)` + `width: 100%` บน `.topbar-left`) ไม่ให้ `.topbar-right` ล้นไปทับ `.view-tabs` (`#view-tab-files`, `#view-tab-preview`) เมื่อเปิดแผงขวา — browser QA console 0, `336 passed` (Windows & `dice-lab`), deploy `dice-lab` (`/api/health` ok)
- `18e80b4`, `00efc59` fix(ui): Phase 4 QA fixes (`web/js/browser.js` ResizeObserver/cleanup, `web/js/inspector.js` `Escape` isolation, `tests/test_workspace_browser.py` 9 SSRF/proxy tests) — `332 passed` (Windows & `dice-lab`), browser QA 0 errors, deploy `dice-lab` (`/api/health` ok)
- `6d736e0` feat(ui): Phase 3 — built-in Browser + local loopback proxy (`app/api/routes/workspace_browser.py`), shared element inspector + comment-to-chat (`web/js/inspector.js`, `web/js/browser.js`, `web/js/preview_app.js`, `web/js/composer.js`, `web/css/inspector.css`)
- `98d1338`, `78baa1d` feat(ui): Phase 2 — responsive Preview switcher (Mobile/Tablet/Desktop + `ResizeObserver`), 3-tier discovery (`app/api/routes/workspace_preview.py`), และ QA fixes (self-preview loop guard, solo viewport height, scaled top anchor, process timeout) — `323 passed`
- `e0579df`, `0798c99` feat(ui): Phase 1 — แถบแท็บ workspace หลายแท็บ + file tree หลายระดับ (`web/js/files.js`, `web/js/workspace.js`, `web/css/workspace.css`, `app/api/routes/workspace.py`, `app/api/routes/workspace_search.py`, `tests/test_workspace_tree.py`) — `318 passed`
- `a4990bc` docs: session summary 2026-12-17
- `7bb4ae1` feat(ui): แท็บ **รีวิว UI** — ชี้ดูชื่อ element, คลิกคอมเมนต์แล้วส่งเข้าแชทอัตโนมัติ (`web/js/review.js`, `web/css/review.css`, `web/js/workspace.js`, `web/index.html`, `web/js/locales/en.js`) — 315 passed, browser QA desktop/mobile console 0, deploy dice-lab
- `82c1285` feat(ui): แผงทำงานด้านขวาแบบ OpenCode — split pane, resizer ลากปรับความกว้าง, แท็บ + เมนู `+` (Browser/Terminal placeholder) (`web/js/workspace.js`, `web/css/workspace.css`, `web/index.html`, `web/js/app.js`, `web/js/files.js`, `web/js/locales/en.js`) — 315 passed, deploy dice-lab
- `45c3609` feat(ui): เปลี่ยน quick action หน้า welcome เป็น Preview / Voice settings (`web/index.html`, `web/js/app.js`, `web/js/locales/en.js`)
- `ca55597` fix(preview): เรนเดอร์ iframe ครั้งเดียวตอน auto-open กันหน้าขาว (`web/js/preview.js`)
- `bdb3e15` fix(ui-proposals): รับ variant เป็น dict จาก tool invoke + แนะนำโมเดลให้ใช้ Preview panel (`app/tools/builtin/ui_proposals.py`)

- `0772bfa` feat(ui-proposals): MCP server แยก `mcp-ui-proposals/` — stdio JSON-RPC stdlib, store ไฟล์ JSON `.ui-proposals/active.json`, preview `127.0.0.1` + `webbrowser.open()`, backup/atomic/guards (`tests/test_ui_proposals_mcp.py`) — 317 passed, ruff clean; ของเดิม built-in ใน `app/` ไม่แตะ; ยังไม่ deploy dice-lab

- `6b96feb` test: isolate auth env in conftest and remove unused mcp-ui-proposals (`tests/conftest.py`) — 313 passed (Windows & dice-lab), browser QA UI Proposals + deploy `dice-lab` (`/api/health` ok)
- `2fd2f84` feat(ui): UI Proposals เฟส 1–3 — tool `propose_ui_variants`, `/api/agent/ui/propose` + `/confirm` (atomic write + backup), drawer `#preview-drawer` (`web/js/preview.js`), toast; ย้าย docs เข้า `docs/{_docs,ui-design,voice,cli}/` (`tests/test_ui_proposals.py`) — 313 passed, ruff clean; ยังไม่ deploy dice-lab

- `a06df1a` fix(voice): กดไมค์ใช้ได้ทั้ง standby/Live/wake, wake ฟื้นหลัง abort/network error, เสียงตอบอ่านเฉพาะ client ที่เริ่ม turn (`web/js/voice.js`, `web/js/stream.js`, `web/js/locales/en.js`, `README.md`) — 307 passed, deploy dice-lab + เปลี่ยน `VOICE_TTS_PROVIDER=edge` (male/female จริง)

- `926b2a2` feat(cli): package `par` CLI สำหรับติดตั้งหลายเครื่อง (`par/pyproject.toml`, `par/install.sh`)

- feat(cli): `par` layout A+B — gutter transcript + pinned status bar (`par/renderer.py`, `par/repl.py`, `par/cli.py`, README, `tests/test_par_cli.py`) — 306 passed; ยังไม่ deploy

- `278d1ac` feat(shared): shared runtime `/api/shared/*` (event broker, coordinator, shared turn, SSE replay) + CLI `python -m par` (`par/`) + Web UI multi-client sync (`web/js/sync.js`) — 303 passed, live e2e ผ่านบน port 8159; ยังไม่ deploy dice-lab
- `7bf0297` fix(css): ensure files-viewer hidden state — add `.files-viewer[hidden] { display:none }` (`web/css/app.css`)
- `54f3a1a` `chore`: ลบ `server9001.log` ออกจาก git และ commit `.gitignore` (`*.log`, `.tmp/`) — พอร์ต `9001` ถูก Chrome DevTools probe `/json/version`, `/json/list` ตลอดเวลา
- `fix(review,preview)`: เพิ่มปุ่ม **ชี้คอมเมนต์หน้า Preview** (`#review-preview-btn` ใน `#workspace-panel-review` — `web/index.html`, `web/js/review.js`, `web/css/review.css`, `web/js/locales/en.js`) สำหรับสลับเข้าแท็บ Preview พร้อมเปิดโหมด `PARInspector` ทันที และอัปเดต `web/js/preview_app.js` ให้ proxy loopback URL ผ่าน `/api/agent/workspace/browser/proxy` เพื่อให้ชี้/คอมเมนต์บน dev server ข้ามพอร์ตได้ — browser QA console 0, deploy dice-lab
- `69e2af4` `feat(security,ui)`: เพิ่มโหมดอนุมัติคำสั่ง `APPROVAL_MODE` (`ask` / `auto_write` / `autopilot`) ใน `app/config.py`, `app/settings_store.py`, `app/security/policy.py` (`SecurityPolicy.from_settings()`), `GET/POST /api/settings/approval` (`app/api/routes/settings.py`), เมนู Settings `#approval-mode` (`web/index.html`, `web/js/settings.js`, `web/js/app.js`, `web/js/locales/en.js`, `web/css/app.css`) + ปุ่ม **อนุมัติ + Auto-pilot** บนการ์ด Approvals (`web/js/approvals.js`), `tests/test_approval_mode.py` — `336 passed`, browser QA console 0, deploy dice-lab
- `91cd881` / `0e28ca1` `feat(preview,ui)`: เพิ่ม tool `open_preview` (`app/tools/builtin/preview_tool.py`, `app/api/routes/workspace_preview.py`, `app/core/agent.py`) สำหรับดันไฟล์/URL ขึ้นแผง Preview พร้อม auto-refresh ใน `web/js/preview_app.js` / `web/js/stream.js` + เมนู `#view-tab-more` บนมือถือ (`web/index.html`, `web/js/workspace.js`, `web/css/workspace.css`, `web/js/locales/en.js`) สำหรับเปิด Browser / Terminal / Review — `333 passed`, browser QA 1440/390 console 0, deploy dice-lab
- `f4d3343` docs: session summary 2026-12-18
- `9741f66` feat(ui): Thai/English language selector (`web/js/i18n.js`, `web/js/locales/en.js`) — segmented control, ≈290 translations, `par:langchange`, browser QA 1280/390 console 0, deploy dice-lab (284 passed)
- `3617802` feat(ui): ML AI Code redesign — token colors, light/dark theme, split CSS (`web/css/{chat,composer,sidebar}.css`), user bubble right, composer pill sync, sidebar groups/search, welcome cards (`web/index.html`) — `node --check` ผ่าน, 278 passed
- `ca81eab` chore(docs): ย้ายไฟล์ Phase1–3 prompt/QA จาก root เข้า `docs/`
- `ab3b276` fix(ui): แก้ QA findings + อัปเกรด Files viewer (`web/js/files.js`, `web/js/app.js`, `web/js/core.js`, `web/js/stream.js`, `web/index.html`, `web/css/app.css`, `tests/test_m7_web_ui.py`) — แท็บ ไฟล์/แชท active ตรง, finalize bubble ตอน Stop, แถบแท็บกลางตรงกลาง, ปุ่มคัดลอกโค้ด, markdown headings `<h1>`–`<h6>`, viewer Rendered/Raw + จำนวนบรรทัด/ขนาด + ขยายแผง; ตรวจ Chrome 1280/390 console 0, `278 passed`, deploy ขึ้น dice-lab (health 200)
- `7903fd8` docs: session summary 2025-12-16
- `db3b94f` feat(ui): Files panel + เปิดโฟลเดอร์/ไฟล์เป็น workspace (`web/js/files.js`, `web/index.html`, `web/css/app.css`, `app/api/routes/workspace.py`, `app/settings_store.py`, `tests/test_workspace_tree.py`) — 277 passed, ruff ผ่าน, ยังไม่ deploy, ยังไม่เช็ค UI ในเบราว์เซอร์

- `9c86066` feat(scheduler): `/remind` command (`app/commands/remind.py` — `in 30m`/`HH:MM`/`tomorrow`/`list`/`cancel` ส่งกลับ WhatsApp ผู้ส่ง), one-shot job รันครั้งเดียวแล้วปิดตัวเอง (`app/scheduler/{runner,models,store}.py`), drawer **Scheduled** ใน Settings (`web/js/scheduler.js`, `web/index.html`, `web/css/app.css`) + `channels.js` ย้ายไป `apiFetch` (`web/js/core.js`) — `267 passed`, ruff ผ่าน, ยังไม่ตรวจ UI ในเบราว์เซอร์, ยังไม่ deploy
- `docs: session summary 2026-12-16` — ปิด session `/remind` + one-shot scheduler

- `dac41df` feat(voice): แยกหน้า **ตั้งค่าเสียง (Voice)** เป็น modal (`web/index.html`, `web/js/settings.js`, `web/js/app.js`) พร้อม slider ปรับความเร็ว (`0.60x–1.60x`) และโทนเสียง (`0.65x–1.35x`) ผ่าน `ffmpeg` (`app/voice/audio.py`, `tts.py`, `app/api/routes/voice.py`, `settings.py`, `app/config.py`) — `255 passed`, TTS `HTTP 200` (1.45s) บน `dice-lab`
- `10938d7` fix(voice): พูดเฉพาะ `final_answer` แทน token ระหว่างเรียก tool (`web/js/stream.js`) — ตรวจบน Chrome (`dice-lab`) ผ่าน, 0 console errors
- `e22cbb0` feat(voice): Live Mode (`#voice-live-btn`), Wake Word (`cupid`/`คิวปิด`), ย้ายปุ่มไมค์มาด้านขวา (`web/index.html`, `web/css/app.css`, `web/js/voice.js`, `settings.js`, `app.js`) — ตรวจ Desktop & Mobile ผ่าน
- `ccb4ba1`, `1133c02` fix(voice): เพิ่ม `gTTS` fallback สำหรับ `edge-tts` WS 1006 และตั้ง `VOICE_TTS_PROVIDER=gtts` บน `dice-lab` (TTS เร็วขึ้นจาก ~28 วิ เหลือ ~0.58 วิ) + แก้ `pickVoice()` ใน `web/js/voice.js`
- `02426b7` feat(voice): sync `/voice` อัตโนมัติ, ตั้งค่า Voice ใน UI, สร้าง S3 `par-voice-906686778649-ap-southeast-2` + IAM `personal-agent-voice-dicelab` + `ffmpeg` + deploy & build `whatsapp-gateway` บน `dice-lab`

- `docs: session summary 2026-12-15 (Phase 3 voice)` — server voice: `app/voice/` (`stt.py` transcribe/whisper, `tts.py` edge-tts retry 3, `audio.py` ffmpeg, `text_for_speech.py`, `limits.py`, `mime.py`), routes `POST /api/voice/stt` + `POST /api/voice/tts` (`app/api/routes/voice.py`), voice note เข้า-ออก WhatsApp/Baileys (`app/channels/voice_notes.py`, `base.py`, `whatsapp.py`, `baileys.py`, gateway `/send-audio`), `VOICE_WHATSAPP_REPLY=text|voice|both`, `VOICE_WEB_ENGINE=server` (`web/js/voice.js`), ปิดท้ายสุภาพ ครับ/ค่ะ ตาม `VOICE_GENDER` (`app/core/voice_persona.py:23`); QA fix P0-1..P2-6 ตาม `Phase3-QA-report.md`; `tests/test_voice_server.py` + `tests/test_voice_persona.py` — `253 passed`, ruff ผ่าน, gateway `tsc` ผ่าน, ยังไม่ deploy
- `docs: session summary 2026-12-15` — Phase 2 voice persona + UI polish + QA fixes: `app/core/voice_persona.py` เติม spoken-delivery layer ผ่าน `AgentRunRequest.voice_mode` (`app/api/routes/agent_shared.py`, `agent_run.py`), UI state pulse/spinner/wave (`web/js/voice.js`, `web/css/app.css`), error ไมค์ recovery 5 วิ + label/ellipsis ไม่ให้ composer ล้น, ล้าง flag ซ่อนไมค์เก่า; `tests/test_voice_persona.py`; ตรวจ Chrome 390/1600 px, console 0, `219 passed`
- `dd5174a` feat(voice): voice chat ในเว็บ Phase 1 — `web/js/voice.js` (STT `th-TH`, TTS แบ่งประโยค 40–200 ตัวอักษร, barge-in ยกเลิก run), `/voice` (`app/commands/voice.py`), `GET/POST /api/settings/voice` (`app/api/routes/settings.py`), `VOICE_ENABLED` / `VOICE_GENDER` (`app/config.py`, `app/settings_store.py`), ปุ่ม 🎤 (`web/index.html`, `web/css/app.css`, `web/js/app.js`, `web/js/stream.js`), `tests/test_voice_web.py` — `211 passed`, ruff ผ่าน, ยังไม่ deploy, ยังไม่เช็ค UI ด้วยตา

- `a6cea04` feat: thinking mode (`THINKING_MODE` off/low/medium/high → `reasoning_effort` ใน `app/providers/bedrock_mantle.py`), `/thinking` ราย session ที่ web + channel ใช้ร่วมกัน (`app/memory/store.py`, `app/api/routes/agent_run.py`, `app/channels/base.py`), `/settings` + `/set KEY value|reset` เขียน override ลง `data/settings.json` (`app/settings_store.py`, `app/commands/settings.py`), slash menu ในกล่องพิมพ์ (`web/js/composer.js`) — `204 passed`, ruff ผ่าน, ยังไม่ deploy, ยังไม่เช็ค UI ในเบราว์เซอร์

- `6b7ed32` refactor: แยก `web/js/app.js` เป็น ES modules (`core.js`, `stream.js`, `sessions.js`, `settings.js`, `approvals.js`, `app.js`) และแยก `app/api/routes/agent.py` เป็น domain modules (`agent_shared.py`, `agent_tools.py`, `agent_sessions.py`, `agent_mesh.py`, `agent_approvals.py`, `agent_run.py` + `agent.py` facade) — `199 passed`, `ruff check app` ผ่าน, deploy ขึ้น dice-lab
- `fcf734f` feat: eval harness (`app/evals/`, `scripts/eval_run.py`, `evals/smoke.yaml` 24 เคส), `web_search`/`fetch_page` (Brave + DuckDuckGo fallback), hybrid memory (`app/memory/hybrid.py` RRF + auto-extraction), cost guard (`app/observability/cost.py`, 429), scheduler (`app/scheduler/` + `data/scheduler.db`), traces drawer (`web/js/traces.js`), process bridge แก้ `WinError 5` — `199 passed` บน Windows, ยังไม่ deploy
- `1e57b02` docs(handoff): session summary 2026-12-14 (สถานะ / ข้อจำกัด / changelog ตรงกับ `fcf734f`)
- `b706567` test: `test_approval_stream_endpoint_registered_once` นับ route ข้าม `_IncludedRouter` ของ Starlette 1.10 (path ภายในยังไม่มี prefix `/api`) + ใช้ suffix match — deploy ขึ้น dice-lab ที่ `b706567` แล้ว (150 tests ผ่าน, health ok)
- `219a8ff` chore: เคลียร์งานค้าง 12 ไฟล์ — ลบ route `/agent/approvals/{run_id}/stream` ตัวซ้ำ (เหลือตัวเดียวที่ `agent.py:682`) + test `test_approval_stream_endpoint_registered_once`, ถอด unused import (config / commands / memory / mesh / skills / remote_tools), ลบ `install.sh` ที่ว่างเปล่า, ขยาย `AGENTS.md`
- `61dbc49` fix: WhatsApp ตอบซ้ำ 2 รอบ — ทุก reply path ใน `ChannelGateway.handle_message` คืน `delivered` ครบ (command / policy / permission) + `agent-bridge.ts` ส่ง fallback เฉพาะ `delivered === false` เท่านั้น + test ชุด `tests/test_channel_delivery.py`
- `877e169` feat: slash commands (`app/commands/`), channel policies (`data/channel_policies.yaml` + `/policy`), modular `ChannelRegistry`, WhatsApp typing/auth + Settings QR UI (`web/js/channels.js`)
- `f3b2c64` fix: skip protocolMessage to prevent double response
- `5bc9687` fix: save WhatsApp QR code as PNG file for easier scanning
- `05eaac8` WhatsApp Gateway: ลบ WebSocket, ใช้ REST API only (`whatsapp-gateway/src/agent-bridge.ts`)
- `13b55b2` WhatsApp Gateway: เปลี่ยน default URL เป็น `100.119.5.0:8000`
- `61a2b4c` WhatsApp Gateway: เก็บ full JID format สำหรับ sending messages
- `0bf655e` WhatsApp Gateway: เพิ่ม `pino-pretty` dependency
- `e70015d` WhatsApp Gateway: เปลี่ยนจาก `ts-node` เป็น `tsx`
- `b0aae15` feat: Add WhatsApp Gateway (Baileys) integration — Node.js gateway + BaileysAdapter + endpoints
- `f2968da` fix: test_whatsapp.py ใช้ `asyncio.run()` แทน `pytest.mark.asyncio`
- `9a7b236` composer: ปุ่ม `+` แนบไฟล์ workspace + model picker ในกล่องพิมพ์ (`web/js/composer.js`, `app/api/routes/workspace.py`, `GET /api/agent/workspace/file`)
- `2fe7153` config ขยาย `$HOME`/`~` ใน `WORKSPACE_ROOT`, `SKILLS_DIR`, `PLUGINS_DIR` (systemd ไม่ขยายให้)
- `32aaab4` docs: handoff block
- `6a926bb` slash command `/session-summary` แทน `/handoff` + tests (`tests/test_handoff.py`)
- `435ad06`, `ebee5fb` handoff ritual + auto facts block (`scripts/handoff.py`)
- `85cca34` UI จำการตั้งค่า + เปิด session ล่าสุดกลับมาอัตโนมัติ
- `c16501a` เพิ่ม `AGENTS.md` (กติกาจัดโค้ด) + handoff block
- `85d1d3f` prompt จากไฟล์ `SOUL.md` / `AGENTS.md` + หน้า Settings
- `045ab11`, `d4b487b`, `3de394a` แก้ deploy (dev req, exec bit) + test ให้รันได้ทั้ง Linux/Windows
- `0a531dc`, `6fb1d9f` แก้ deploy systemd (path `/mnt/data/...`, `.env` ซ้ำ/จุลภาค) + เอกสาร
- `708c263` เขียน handoff ใหม่ + ลบไฟล์ทดสอบชั่วคราว
