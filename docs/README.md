# 📁 docs/ - Prompts & Documentation

โครงสร้างไฟล์สำหรับเก็บ prompts และ documentation ของ `personal-agent`

---

## 📂 โครงสร้าง

```
docs/
├── ui-design/        # Prompts สำหรับ UI Proposals feature
├── voice/            # Prompts สำหรับ Web Voice feature
├── cli/              # Prompts สำหรับ CLI tools
└── _docs/            # General documentation (PLAN, API specs, etc.)
```

---

## 📂 ui-design/ - UI Proposals Feature

Prompts สำหรับ feature "Propose UI & Live Preview with Confirm"

| ไฟล์ | คำอธิบาย |
|------|----------|
| `Phase1-implement_prompt.md` | Backend API + Tool Schema |
| `Phase1-qa_prompt.md` | QA: Backend verification |
| `Phase2-implement_prompt.md` | Frontend Preview Panel + Iframe |
| `Phase2-qa_prompt.md` | QA: Frontend browser testing |
| `Phase3-implement_prompt.md` | Confirm Action + File Overwrite |
| `Phase3-qa_prompt.md` | QA: E2E verification |

---

## 📂 voice/ - Web Voice Feature

Prompts สำหรับ feature "Browser Speech-to-Text & Text-to-Speech"

| ไฟล์ | คำอธิบาย |
|------|----------|
| `Phase1-implement_prompt.md` | Browser STT/TTS + Settings |
| `Phase1-qa_prompt.md` | QA: Phase 1 verification |
| `Phase2-implement_prompt.md` | Voice Persona + UI Polish |
| `Phase3-implement_prompt.md` | Server STT / WhatsApp voice |
| `Phase3_newfixed.md` | Fixed version of Phase 3 |
| `Phase3-QA-report.md` | QA Report for Phase 3 |
| `voice_discovery.txt` | Research notes |

---

## 📂 cli/ - CLI Tools

Prompts สำหรับ CLI development

| ไฟล์ | คำอธิบาย |
|------|----------|
| `CLI-master_prompt.md` | CLI implementation prompt |

---

## 📂 _docs/ - General Documentation

เอกสารทั่วไปที่ไม่ใช่ prompts

| ไฟล์ | คำอธิบาย |
|------|----------|
| `PLAN.md` | Project planning notes |
| `SHARED_API.md` | Shared API specifications |
| `WHATSAPP_SETUP.md` | WhatsApp gateway setup guide |

---

## 🔖 Naming Convention

### Implement Prompts
```
Phase{N}-implement_prompt.md
```
- สำหรับส่งให้ Implementation Agent
- ใช้ snake_case

### QA Prompts
```
Phase{N}-qa_prompt.md
```
- สำหรับส่งให้ QA Agent (Cupid)
- ใช้ snake_case

---

## 🚀 Workflow

```
Phase N:
  1. ส่ง Phase{N}-implement_prompt.md → Implementation Agent
  2. รอ implement เสร็จ
  3. ส่ง Phase{N}-qa_prompt.md → Cupid QA
  4. ถ้า FAIL → ส่งกลับ Phase N
  5. ถ้า PASS → ไป Phase N+1
```

---

*สร้างโดย Cupid 💘*
