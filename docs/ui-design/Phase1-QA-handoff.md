# Handoff Report — UI Proposals Phase 1 (Implementation → QA)

- วันที่ส่งต่อ: 2026-12-16
- ผู้ส่ง: implementation session (Phase 1)
- ผู้รับ: QA session (`docs/ui-design/Phase1-qa_prompt.md`)
- ขอบเขตที่ทำ: Backend API + Tool Schema + Memory State (ไม่มี frontend)
- สถานะโค้ด: อยู่ใน working tree ยังไม่ commit
- สเปกอ้างอิง: `docs/ui-design/Phase1-implement_prompt.md`

## สรุปสั้น

Phase 1 ทำงานครบทั้ง 4 task ตามสเปก: tool `propose_ui_variants`, in-memory store,
endpoint `POST/GET/DELETE /api/agent/ui/propose`, และ router ใน `app/main.py`
พร้อม auth `Role.ADMIN` ทุก route ผลรัน suite ปัจจุบัน: **307 passed** และ ruff clean

## ไฟล์ที่สร้าง

| ไฟล์ | บรรทัด | หน้าที่ |
|---|---|---|
| `app/memory/ui_proposals.py` | 50 | `UIProposalStore` (`save_proposal` / `get_proposal` / `clear_proposal`) + singleton `get_ui_proposal_store()` + `reset_ui_proposal_store()` สำหรับเทสต์ |
| `app/tools/builtin/ui_proposals.py` | 79 | tool `propose_ui_variants`: pydantic schema `ProposeUIVariantsArgs` / `UIVariant`, `resolve_safe_target()`, `ProposeUIVariantsTool` |
| `app/api/routes/ui_proposals.py` | 57 | route `POST /propose` (201), `GET /propose` (200), `DELETE /propose` (200) ใต้ prefix `/api/agent/ui` |

## ไฟล์ที่แก้

| ไฟล์ | การเปลี่ยน |
|---|---|
| `app/main.py:18,70` | import router และ `include_router(ui_proposals.router, prefix="/api/agent/ui", tags=["ui-proposals"])` |
| `app/tools/builtin/__init__.py:26,55,70` | import + `registry.register(ProposeUIVariantsTool())` + export |
| `tests/test_m2_tools.py:197` | เพิ่ม `propose_ui_variants` เข้าชุด `ui_tools` ในรายการ tool ที่ test คาดหวัง |
| `app/api/routes/shared_sessions.py`, `app/core/shared_turn.py`, `tests/test_shared_sessions.py` | ลบ unused import / ตัวแปรค้าง 1 ชุดให้ ruff ผ่าน (ไม่เปลี่ยนพฤติกรรม) |

หมายเหตุ: สเปกเขียนว่า "register tool in `app/tools/registry.py`" แต่โค้ดจริงใช้ pattern
ของ repo คือลงทะเบียนใน `register_builtin_tools()` ที่ `app/tools/builtin/__init__.py` แล้ว
`ToolRegistry` โหลดจากที่นั่น — tool จึงปรากฏใน `ToolRegistry.list_tools()` ตามปกติ

## พฤติกรรมจริงของ API (ให้ QA เทียบกับ expected)

- **Auth:** ทุก route ใช้ `dependencies=[Depends(require_auth(Role.ADMIN))]`
  (`app/api/routes/ui_proposals.py:24,43,52`) — ไม่มี token → 401, READER → 403, ADMIN → ผ่าน
  - **กับดักสำคัญ:** ถ้า env ไม่มีทั้ง `PAR_API_TOKEN` และ `PAR_READONLY_TOKEN`
    ระบบจะเข้า open local dev mode (`app/security/auth.py:152-154`) คืน role ADMIN ทันที
    ทำให้ Test 7 (Auth Required) ได้ 201 แทน 401 — ต้องรันเซิร์ฟเวอร์พร้อม token จริงตอนทดสอบ auth
- **POST `/api/agent/ui/propose`**
  - payload ถูกต้อง → **201** `{"status":"success","proposal_id":"<hex32>"}`
  - `target_file_path` นอก workspace หรือเป็น absolute path → **400** พร้อม detail
    (`Access denied: ...` / `must be relative to workspace`)
  - `variants` นอกช่วง 2–3, field ว่าง/ขาด → **422** (FastAPI/pydantic validation)
  - POST ซ้ำจะ **เขียนทับ** proposal เดิม (มี active proposal ได้ทีละชุด) และออก `proposal_id` ใหม่
- **GET `/api/agent/ui/propose`** → object ที่เก็บอยู่ (`proposal_id`, `target_file_path`,
  `variants`, `created_at` ISO UTC) หรือ `null` เมื่อยังไม่มี/ถูกล้าง
- **DELETE `/api/agent/ui/propose`** → **200** `{"status":"success"}` แล้ว GET ต่อได้ `null`
- **Tool:** `ProposeUIVariantsTool.run()` ตรวจ path ด้วย `resolve_safe_target()` เช่นเดียวกัน
  ถ้า path ผิดจะคืน string `"Error: ..."` (ไม่ raise) และบันทึกลง store เดียวกับ route
  `risk_level = RiskLevel.READ_ONLY` เพราะเขียนแค่ in-memory ไม่แตะดิสก์ (จึงไม่ต้องรอ approval)

## สิ่งที่ตรวจแล้วในรอบ implement

- `python -m pytest -q` → `307 passed in 29.41s` (Windows, Python 3.9 system)
- `ruff check app tests --output-format=concise` → `All checks passed!`
- Smoke ผ่าน `TestClient`: POST 201 / GET 200 / DELETE 200 / path traversal 400 /
  variants 1 รายการ 422 / ไม่มี token 401

## จุดเสี่ยงที่ QA ควรเจาะ (ยังไม่มีเทสต์เฉพาะของ endpoint เหล่านี้)

1. **ไม่มีไฟล์เทสต์เฉพาะของ UI proposals** — ตอนนี้มีแค่ `tests/test_m2_tools.py:197`
   ที่เช็กว่ามี tool ในรีจิสทรี ยังไม่มีเทสต์ route/store/path validation
2. **In-memory ต่อ process** — proposal หายเมื่อรีสตาร์ต และถ้ารันหลาย worker แต่ละ worker
   จะเห็นคนละชุด (`app/memory/ui_proposals.py:40`) ควรระบุว่าเป็นข้อจำกัดที่ยอมรับได้ของPhase 1
3. **ไม่เช็กว่าไฟล์ปลายทางมีอยู่จริง** — `resolve_safe_target()` แค่ resolve ให้อยู่ใน
   `WORKSPACE_ROOT` จึงยอมรับ path ที่ยังไม่มีไฟล์ (เช่น `web/test/TestComponent.html` ตาม
   ตัวอย่างใน QA prompt) — ตรวจว่าตรงเจตนาสเปก
4. **Symlink / path แปลก ๆ** — ลอง symlink ชี้นอก workspace, path แบบ absolute ของ Windows
   (`C:\...`), `web/../../x`, และ path ที่ resolve กลับเข้า workspace (เช่น `web/../web/x`)
5. **ขอบเขต validation** — duplicate `id` ระหว่าง variants, `code_content` ขนาดใหญ่,
   whitespace-only strings (schema ใช้ `min_length=1` จึงผ่าน `" "` ได้)
6. **GET คืนสำเนา** — `get_proposal()` คืน copy ของ dict/variants แก้จากนอก store ไม่กระทบ state
   (ตรวจว่าพฤติกรรมนี้ถูกต้อง)
7. **ของเดิมที่ถูกแก้** — `tests/test_m2_tools.py` และ `tests/test_shared_sessions.py`
   ถูกแก้ในรอบนี้ ควร review ว่าเป็นการเปลี่ยน expectation ที่สมเหตุสมผล ไม่ได้ลดความเข้มของเทสต์

## วิธีรันซ้ำให้ QA

```bash
python -m pytest -q
ruff check app tests --output-format=concise
python -m uvicorn app.main:app --host 127.0.0.1 --port 8137   # เลี่ยง 8000 ที่อาจไม่ว่าง
# ต้อง export PAR_API_TOKEN (และถ้าจะทดสอบ READER: PAR_READONLY_TOKEN) ก่อนรัน ไม่งั้นเป็น open dev mode
```

`git status` ปัจจุบัน: โค้ด Phase 1 (3 ไฟล์ใหม่ + `app/main.py`, `app/tools/builtin/__init__.py`,
`tests/test_m2_tools.py`) ยังไม่ commit; ยังมีไฟล์ docs เดิมที่ถูกลบ/ย้ายโดยผู้ใช้ (ไม่เกี่ยวกับ Phase 1)
และไฟล์ใหม่ใน `docs/ui-design/`, `docs/voice/`, `docs/_docs/`, `docs/cli/` — QA ไม่ควรแตะส่วนนั้น

## สถานะส่งต่อ

- [x] Tool `propose_ui_variants` ลงทะเบียนและเรียกได้
- [x] POST / GET / DELETE ทำงานตามสเปก
- [x] Path traversal → 400, variants ผิดจำนวน → 422
- [x] pytest 307 passed, ruff clean
- [ ] QA ตรวจตาม `docs/ui-design/Phase1-qa_prompt.md` และสรุป PASS/FAIL
- [ ] ตัดสินใจว่า "พร้อมเข้า Phase 2" หรือไม่ (ยังไม่ commit)
