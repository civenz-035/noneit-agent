# Session handoff — Personal Agent Runtime

> **กติกาการจัดโค้ด:** อ่าน `AGENTS.md` ก่อนเพิ่มฟีเจอร์ (1 ฟีเจอร์ = 1 โมดูล, ไฟล์ไม่เกิน ~600 บรรทัด, ห้ามทำ UI พัง)
> ไฟล์นี้คือจุดเริ่มงานของ session ใหม่ — อ่านแล้วทำงานต่อได้เลย ไม่ต้องเดา

<!-- HANDOFF:FACTS:START -->
> **อัปเดตล่าสุด:** 2026-12-16 06:48 · commit `9741f66` (master)
> **ไฟล์ค้างแก้:** 2 · **commit ล่าสุด:** feat(ui): add Thai/English language selector with full i18n coverage
> **tests:** 284 passed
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
- **UI redesign สไตล์ ML AI Code (commit `3617802`, ยังไม่ตรวจในเบราว์เซอร์):** token สี/ระยะ/ตัวอักษร + ธีมสว่าง `:root[data-theme="light"]` (`web/css/app.css`) สลับด้วยปุ่ม `#theme-toggle` ในเมนู Settings จำค่าใน `par_ui_prefs.theme` (`web/js/theme.js`); แยก CSS เป็น `web/css/chat.css` / `web/css/composer.css` / `web/css/sidebar.css`; chat bubble ผู้ใช้ชิดขวา + brand mark SVG + tool log เป็น chip มีจุดสถานะ (running/done/waiting/error) และ error state (`web/js/stream.js`); composer pill เดียว sync สถานะ `has-text`/`is-busy` (`web/js/composer.js`); sidebar จัดกลุ่มเซสชัน วันนี้/เมื่อวาน/7 วันก่อน/เก่า + ช่องค้นหา `#session-search` (`web/js/sessions.js`); welcome การ์ด 4 ปุ่มพร้อมไอคอน SVG (`web/index.html`)
- **Files panel + เปิดโฟลเดอร์เป็น workspace:** แถบแท็บกลาง (แชท/ไฟล์) + แผง `ไฟล์` ด้านขวา (`web/js/files.js`) — ค้นหา, file tree, viewer (.md เรนเดอร์ / อื่น raw) พร้อมสลับ `Rendered / Raw`, แสดงจำนวนบรรทัด+ขนาดไฟล์, ปุ่มขยายแผง `⤢`; ปุ่ม `+` มี "เปิดโฟลเดอร์เป็น workspace…" (browse ทั้งเครื่อง, ตั้ง `WORKSPACE_ROOT` ระหว่างรันผ่าน `POST /api/agent/workspace/root` — `app/api/routes/workspace.py`, `app/settings_store.py` ไม่ต้อง restart แล้ว) และ "เปิดไฟล์…" แนบเป็น context; เพิ่มปุ่ม ■ หยุด run (finalize bubble ตอน cancel) + ปุ่มคัดลอกข้อความ/โค้ด และ markdown headings (`web/js/app.js`, `web/js/stream.js`, `web/js/core.js`) — QA Chrome 1280/390 ผ่าน console 0, deploy ขึ้น dice-lab แล้ว
- **Login:** หน้าใส่ token + HttpOnly cookie (`web/js/auth.js`, `app/api/routes/auth.py`, `scripts/setup_auth.py`) — ตรวจ flow login ที่ 127.0.0.1 แล้ว; dice-lab ยังไม่ได้ตั้ง `PAR_API_TOKEN`
- **ความจำฝั่ง UI:** เปิดกลับมาที่ session ล่าสุด + จำ model / step / mesh / sidebar (`localStorage`)
- **Eval harness:** `app/evals/` + `scripts/eval_run.py` + `evals/smoke.yaml` (24 เคส) — รายงาน pass rate / latency / tokens ต่อเคส ใช้เป็น safety net ก่อนแก้ prompt
- **Web tools:** `web_search` + `fetch_page` (`app/tools/builtin/web_tools.py`) — Brave Search อัตโนมัติเมื่อมี `BRAVE_SEARCH_API_KEY`, ไม่งั้น DuckDuckGo (`WEB_SEARCH_PROVIDER` บังคับได้), กันเนื้อหา untrusted + cache หน้าเว็บ
- **Hybrid memory:** `app/memory/hybrid.py` (RRF 0.6 keyword / 0.4 embedding, hashing embedder ทำงาน offline) + auto-extraction (`extraction.py`) — ใช้ใน agent recall และ `GET /api/memory?q=`
- **Cost guard:** `app/observability/cost.py` — ledger รายวัน, `GET /api/agent/costs`, เกินงบตอบ 429; `MAX_RUN_COST_USD` / `MAX_DAY_COST_USD` (0 = ไม่จำกัด ค่าเริ่มต้น)
- **Scheduler:** `app/scheduler/` (`cron.py`, `runner.py`, `store.py`) + `data/scheduler.db` — cron/interval jobs, **one-shot job** (รันครั้งเดียวแล้วปิดตัวเอง), slot กันรันซ้ำ, เก็บประวัติ, เริ่มจาก lifespan; API ที่ `app/api/routes/scheduler.py`
- **`/remind` + drawer Scheduled:** `app/commands/remind.py` (`/remind in 30m`, `HH:MM`, `tomorrow`, `list`, `cancel`) สร้าง one-shot job ส่งกลับ WhatsApp ผู้ส่งอัตโนมัติ; UI จัดการ job จาก drawer ใน Settings (`web/js/scheduler.js`) และ `web/js/channels.js` ย้ายไปใช้ `apiFetch` (`web/js/core.js`) รับ token แล้ว
- **Traces UI:** drawer `web/js/traces.js` เสียบ traces API ที่มีอยู่ (ไม่ใช่หน้าใหม่บน top bar)
- **Process bridge:** `app/tools/process_bridge.py` — spawn child ผ่าน `subprocess` ใน thread แทน asyncio transport → แก้ `WinError 5` ที่เคยทำให้ shell / MCP สองตัวล้มบน Windows
- **Thinking mode:** `THINKING_MODE` (off/low/medium/high) ใน `app/config.py` ส่งเป็น `reasoning_effort` ที่ `app/providers/bedrock_mantle.py`; `/thinking <level>` ตั้งราย session (เก็บใน session store) และ web + channel ใช้ค่าเดียวกัน
- **ตั้งค่าจากแชท:** `app/settings_store.py` + `app/commands/settings.py` — `/settings` ดูค่าทุกตัวพร้อม source, `/set KEY value` / `/set KEY reset` เขียน override ลง `data/settings.json` (0600, git-ignored) ทับ env ตอน `get_settings()`; secret แสดงแบบ mask และ key ที่ต้อง restart ถูกปฏิเสธ
- **Slash menu ในกล่องพิมพ์:** `web/js/composer.js` — พิมพ์ `/` แล้วกรอง/เลือกด้วยลูกศร + Enter/Tab, Esc ปิด (คำสั่งชุดเดียวกับ channel)
- **Voice chat ในเว็บ (Phase 1–3+):** `web/js/voice.js` — ปุ่ม 🎤 + `Live` (คุยต่อเนื่อง) ย้ายไปด้านขวาข้างปุ่มส่ง, Wake Word (`cupid` / `คิวปิด`), พูดเฉพาะ `final_answer` (`web/js/stream.js`), หน้า **ตั้งค่าเสียง (Voice)** แยกเป็น modal (`web/index.html`, `web/js/settings.js`) ปรับความเร็ว/โทนเสียงทุ้ม-แหลม + ทดสอบเสียง; sync `/voice` อัตโนมัติ; `app/core/voice_persona.py` เติม spoken-delivery layer
- **Server voice (Phase 3):** `app/voice/` (`stt.py` transcribe/whisper, `tts.py` edge-tts + gTTS fallback, `audio.py` ffmpeg convert & speed/pitch), `POST /api/voice/stt` + `POST /api/voice/tts`; WhatsApp voice note เข้า-ออก Cloud API & Baileys (`VOICE_WHATSAPP_REPLY=both` บน `dice-lab`, S3 `par-voice-906686778649-ap-southeast-2`); `tests/test_voice_server.py`
- **Deploy:** `dice-lab` (LightSail) รันด้วย systemd, deploy คำสั่งเดียว (`278 passed` ทั้ง Windows และ Linux)

## บริการที่รันอยู่

| เครื่อง | URL | โหมด |
|---|---|---|
| `window` (Windows) | <http://100.69.181.45:8000/ui/> | dev, uvicorn `--reload` ผ่าน `run.ps1` |
| `dice-lab` (LightSail) | <http://100.119.5.0:8000/ui/> | production, `personal-agent.service` (systemd) |

## ต้องทำด่วน (ทำก่อนฟีเจอร์ใหม่)

1. **ตรวจ UI redesign ในเบราว์เซอร์ที่ 390/1280px แล้ว deploy** — ยังไม่เคยเห็น rendered: เช็ค overflow, contrast ของธีมสว่าง, กล่อง composer บนมือถือ, การ์ด welcome (`web/css/chat.css`, `web/css/composer.css`, `web/css/sidebar.css`, `web/css/app.css`, `web/js/theme.js`, `web/js/stream.js`, `web/js/composer.js`, `web/js/sessions.js`)
2. **ตั้ง `PAR_API_TOKEN` บน dice-lab แล้ว deploy** — `/api/auth/status` ยังตอบ `auth_required:false`, ใครใน tailnet เข้าได้และสั่ง agent รัน tool ได้ (login modal + cookie พร้อมแล้ว: `web/js/auth.js`, `app/api/routes/auth.py`, `scripts/setup_auth.py`)
3. **Files viewer ยังอ่านได้อย่างเดียว** — เพิ่ม Download / Edit (`PUT /api/agent/workspace/file`) ตามไอเดียข้อ 1 ใน Backlog (`web/js/files.js`, `web/index.html`, `web/css/app.css`, `app/api/routes/workspace.py`); search ในแผงไฟล์ยังไม่ recursive (ไอเดียข้อ 4)

## ปัญหา / ข้อจำกัดที่รู้อยู่

- **baseline test บน Windows ไม่มี failure แล้ว:** `278 passed` (เดิม 3 ตัวล้มด้วย `WinError 5` เพราะ asyncio transport สร้าง named pipe ไม่ได้ — แก้แล้วด้วย `app/tools/process_bridge.py` ที่ spawn ผ่าน `subprocess` + thread) ถ้าเจอ `WinError 5` ใหม่ให้ดูที่ bridge ก่อน ไม่ใช่ลด test
- **Files viewer:** อ่านไฟล์ได้สูงสุด 64KB (`MAX_ATTACH_BYTES`) ส่วนที่เกินถูกตัด, ยังแก้ไข/ดาวน์โหลดไม่ได้; ช่องค้นหาในแผงไฟล์กรองเฉพาะรายการในโฟลเดอร์ที่เปิดอยู่ ยังไม่ค้นข้ามโฟลเดอร์
- **ปุ่มคัดลอก (`navigator.clipboard`):** ต้องเป็น secure context (localhost/127.0.0.1 ใช้ได้ — ทดสอบผ่าน) บน `http://<tailscale-ip>:8000` เบราว์เซอร์อาจบล็อก clipboard แล้วปุ่มขึ้น `✕`; ถ้าต้องใช้จริงบน tailnet ต้องมี fallback (`execCommand("copy")` หรือ HTTPS)
- **Brave ต้องมี key บนเครื่องนั้น:** Windows อ่าน `~/.env.secret` ผ่าน `run.ps1`, dice-lab ผ่าน systemd unit — ไม่มีไฟล์นี้ก็ไม่พัง แต่ `web_search` จะใช้ DuckDuckGo
- **`app/evals/` ยิงโมเดลจริง:** `scripts/eval_run.py` ต้องมี proxy ที่ใช้ได้ และกิน token/เงินจริง (ตั้ง `MAX_DAY_COST_USD` ถ้าอยากกันงบ)
- **WhatsApp Baileys 401 error:** Session ถูก revoke หรือ banned → ต้องสแกน QR ใหม่ หรืออาจต้องใช้เบอร์ใหม่ (Unofficial API risk)
- **Proxy ไม่มี auth:** `http://100.119.5.0:4098` เปิด `/shutdown` ได้ ใครใน tailnet ก็เรียกได้ — อย่า expose ออกนอก tailnet
- **โมเดลบางตัวหลอน tool:** `deepseek.v3.1` บางครั้งอ้างว่าสร้างไฟล์แล้วโดยไม่เรียก tool → ดู worklog ว่ามี `tool_call` จริงหรือไม่
- **Approve endpoint:** `POST /api/agent/approvals/{run_id}` เป็น blocking (คืนผลครั้งเดียว) — ต้องใช้ `POST /api/agent/approvals/{run_id}/stream` ถ้าอยากได้ SSE ระหว่าง resume (route นี้มีตัวเดียวแล้วที่ `app/api/routes/agent.py:682`)
- **ข้อมูลแยกต่อเครื่อง:** `data/sessions.db` และ `data/prompts/` ของ Windows กับ dice-lab ไม่แชร์กัน
- **localStorage ผูกกับ origin:** `100.69.181.45:8000` กับ `100.119.5.0:8000` คนละที่เก็บ การตั้งค่าไม่ sync
- **Windows Python 3.9.13:** ใช้ `Optional[...]`, `List[...]` เท่านั้น ห้าม `X | None`
- **Static cache:** แก้ JS/CSS แล้วต้อง `Ctrl+F5`
- **UI redesign (`3617802`) ยังไม่ผ่านตาในเบราว์เซอร์:** environment ที่รัน session นี้ไม่มี browser/preview tool จึงยังไม่ตรวจ rendered ที่ 390/1280px — โดยเฉพาะ contrast ของธีมสว่าง (`:root[data-theme="light"]` ใน `web/css/app.css`) และ composer pill บนมือถือ; สิ่งที่ยืนยันแล้วคือ `node --check` ผ่านทุก JS และ pytest `278 passed` — ตรวจก่อน deploy ตามข้อ 1 ใน ต้องทำด่วน
- **picker เปิดโฟลเดอร์เป็น API browse ไม่ใช่ native dialog:** เบราว์เซอร์ส่งพาธเครื่องขึ้นเซิร์ฟเวอร์ตรง ๆ ไม่ได้ → พิมพ์พาธ/คลิกเลื่อยลง; `browse`/`set root` เป็น ADMIN เท่านั้น และเปลี่ยน root ขยายขอบเขต file/shell tool ได้ — เปิดโฟลเดอร์ใหม่แล้ว run ถัดไปอ่านโฟลเดอร์นั้นทันที
- **แนบไฟล์จำกัดใน `WORKSPACE_ROOT`:** Windows = โฟลเดอร์โปรเจกต์, dice-lab = `/home/ubuntu` (คนละที่) → path ที่พิมพ์ต้องอยู่ใต้ root ของเครื่องนั้น ( repo dice-lab ย้ายมาอยู่ `/home/ubuntu/personal-agent` แล้ว)
- **badge `Free`:** ขึ้นเฉพาะ model id ที่มีคำว่า `free` — proxy ปัจจุบันยังไม่มีโมเดล چنینชื่อ

- **Thinking mode ขึ้นกับ proxy:** ค่าส่งเป็น `reasoning_effort`; ถ้า proxy/โมเดลไม่รับฟิลด์นี้จะถูกเมิน (ไม่ error) — ต้องยิงจริงเทียบก่อนสรุปว่าโมเดลคิดมากขึ้น
- **`data/settings.json` ไม่ถูก sync ข้ามเครื่อง:** override จาก `/set` อยู่ต่อเครื่อง (เหมือน `data/prompts/`) — ต้องตั้งซ้ำบน dice-lab, ไฟล์ต้องคง permission 0600 และห้าม commit
- **Voice ใช้ API ของเบราว์เซอร์ ไม่ใช่เซิร์ฟเวอร์:** STT = Web Speech API (มีใน Chrome/Edge, Firefox ไม่มี — ปุ่มจะซ่อน), TTS = `speechSynthesis` ของเครื่อง เสียงจึงขึ้นกับ OS และการเลือก female/male เป็น heuristic จากชื่อ voice (Windows มี Thai voice เดียว → male fallback + pitch 0.9); ตรวจ UI แล้วที่ 390/1600 px console error = 0 แต่ยังไม่ได้ทดสอบไมค์ผ่าน `100.69.181.45:8000` — ถ้าเจอ error `network` ให้ลอง `http://localhost:8137/ui/` (Chrome มักไม่ให้ Web Speech API บน origin ที่ไม่ใช่ secure context)
- **สถานะเสียง sync อัตโนมัติ:** `/voice` และหน้า Settings (`web/js/settings.js`, `web/js/voice.js`) sync ทันทีหลังสั่งคำสั่ง, เปิดเมนูตั้งค่า, หรือกลับเข้าหน้าต่าง (ยังเหลือแค่กรณีเปิดหลายแท็บพร้อมกันโดยไม่สลับโฟกัส)
- **Voice Phase 3 ต้องมีของบนเครื่องที่รัน:** provider `transcribe` (`app/voice/stt.py`) ต้องมี AWS credentials + S3 bucket ที่ put/delete ได้ + `VOICE_TRANSCRIBE_BUCKET`/`VOICE_AWS_REGION` (ffmpeg ใช้เฉพาะตอนแปลง/ตัดเสียง); `edge-tts` (`app/voice/tts.py`) ต้องต่ออินเทอร์เน็ต ไม่งั้น `/api/voice/tts` ตอบ 503; whisper ใช้ `VOICE_STT_URL`/`VOICE_STT_API_KEY`
- **ขีดจำกัด voice note:** 10 MB / 2 นาที / 4,000 ตัวอักษร (`app/voice/limits.py`) — clip ใหญ่กว่านี้ถูกปฏิเสธ ไม่ถูกย่อ; ตอบเป็นเสียงพลาดแล้ว fallback เป็นข้อความเสมอ (`app/channels/base.py`)

## ไอเดียต่อยอด (session ถัดไป — ต่อจาก UI สไตล์ ML AI Code)

1. **Files viewer: Download / PDF / Edit** — ปุ่ม Download (บันทึกไฟล์จาก `/api/agent/workspace/file`), Export/Print PDF (`@media print`), โหมด Edit + `PUT /api/agent/workspace/file` (จำกัดขนาด, ห้ามเขียน `data/prompts/`, ต้องมี approval หรือ ADMIN) — `web/js/files.js`, `web/index.html`, `web/css/app.css`, `app/api/routes/workspace.py`
2. **ลากขอบแผงไฟล์ปรับความกว้าง + จำค่า** — แทน/เสริมปุ่ม `⤢` เดิม, เก็บความกว้างใน `localStorage` — `web/css/app.css`, `web/js/files.js`
3. **แท็บ `Changes` / `Terminal` ในแผงขวา** — `Changes` = `git diff --stat` / `git diff` ของ workspace แบบอ่านอย่างเดียว; `Terminal` = view log/คำสั่งล่าสุดหรือเรียก shell ผ่าน approval (ถ้าโค้ดโตให้แยกโมดูลใหม่ ไม่ยัดใน `files.js`) — `web/index.html`, `web/css/app.css`, `web/js/files.js`, `app/api/routes/workspace.py`
4. **Search ทั้ง workspace แบบ recursive + auto-refresh** — endpoint `/api/agent/workspace/search?q=` (ข้าม `.git`, `node_modules`, จำกัดจำนวนผล) และแจ้งเตือน/รีเฟรชเมื่อไฟล์ในโฟลเดอร์เปลี่ยน — `app/api/routes/workspace.py`, `web/js/files.js`
5. **Draft persistence + rename session + export แชท (JSON/MD)**
6. **Composer: drag & drop ไฟล์เข้ากล่องพิมพ์** (เลือกไฟล์จาก workspace เสร็จแล้วผ่านแผงไฟล์ / ปุ่ม +)
7. **หน้า Settings: จัดการ token, ดู path/DB, health ของ proxy**
8. **Auth แบบจริงจัง (ถ้าจะเปิดนอก tailnet)** — cookie login มีแล้ว แต่ต้องตั้ง `PAR_API_TOKEN` บน dice-lab
9. **เพิ่ม Discord / Telegram adapter ใน `app/channels/`** (โครงสร้าง `ChannelRegistry` + `ChannelPolicyStore` พร้อมแล้ว)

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

- `3617802` feat(ui): redesign สไตล์ ML AI Code — token สี/ระยะ/ตัวอักษร + ธีมสว่าง/มืด สลับจากเมนู Settings (`web/js/theme.js`, `web/css/app.css`), แยก CSS `web/css/{chat,composer,sidebar}.css`, bubble ผู้ใช้ชิดขวา + brand mark + tool chip มีจุดสถานะ (`web/js/stream.js`), composer pill sync `has-text`/`is-busy` (`web/js/composer.js`), sidebar จัดกลุ่มตามวัน + ค้นหา (`web/js/sessions.js`), welcome การ์ด 2×2 พร้อมไอคอน SVG (`web/index.html`) — `node --check` ผ่าน, `278 passed`, ยังไม่ตรวจ UI ในเบราว์เซอร์, ยังไม่ deploy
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
