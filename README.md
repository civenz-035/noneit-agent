# NoneIT Agent (สำหรับเพื่อนๆ non-IT)

**ใช้งานง่ายสุด: แค่ Copy 1 Command → Paste → Enter → ทำงานเอง**

## 🌟 สำหรับเพื่อนๆ ที่ไม่ใช่ IT (ใช้งานง่ายสุด)

### **Windows 10/11 (ง่ายที่สุด)**
👇 **แค่ Copy command นี้ไปวางใน Terminal แล้วกด Enter:**
```powershell
iwr -Uri https://raw.githubusercontent.com/civenz-035/noneit-agent/main/install.bat -OutFile install.bat; .\install.bat
```

**หรือ (ทางเลือก):**
1. **Download ZIP:** [https://github.com/civenz-035/noneit-agent/archive/refs/heads/main.zip](https://github.com/civenz-035/noneit-agent/archive/refs/heads/main.zip)
2. **คลิก install.bat**
3. **ทำตามขั้นตอนบนหน้าจอ**

### **Mac/Linux**
👇 **แค่ Copy command นี้:**
```bash
curl -L https://raw.githubusercontent.com/civenz-035/noneit-agent/main/install.sh -o install.sh && chmod +x install.sh && ./install.sh
```

## ✅ ระบบทำงานอัตโนมัติ:
1. **ตรวจสอบ Python** → ติดตั้งถ้ายังไม่มี
2. **สร้าง virtual environment** (.venv) → ไม่รบกวนระบบ
3. **ติดตั้ง dependencies** → โปรแกรมช่วยทำงาน
4. **Auto-port detection** → ถ้า Port 8000 ถูกใช้ → เปลี่ยนเป็น 8001, 8002, ...
5. **เปิด Web UI** → http://127.0.0.1:8000/ui/ (ปรับพอร์ตอัตโนมัติ)

## 🚀 หลังจากติดตั้ง
**เริ่มใช้งาน:** คลิก `start.bat` (Windows) หรือ `./start.sh` (Mac/Linux)
**โปรแกรมเปิดที่:** http://127.0.0.1:8000/ui/ หรือพอร์ตที่ระบบเลือกให้

## First-Run GUI Setup

When no model is configured yet, **Settings → Providers** opens automatically.

Built-in presets (all OpenAI-compatible):
- **OpenAI** (`https://api.openai.com/v1`)
- **OpenRouter** (`https://openrouter.ai/api/v1`)
- **Google Gemini** (`https://generativelanguage.googleapis.com/v1beta/openai`)
- **Groq** (`https://api.groq.com/openai/v1`)
- **DeepSeek** (`https://api.deepseek.com/v1`)
- **Ollama (Local)** (`http://127.0.0.1:11434/v1`)
- **LM Studio (Local)** (`http://127.0.0.1:1234/v1`)
- **Bedrock Proxy** (`http://127.0.0.1:4098`)
- **Custom OpenAI-Compatible** (vLLM, LiteLLM, etc.)

Click **Test & List Models** to verify connectivity and populate available model IDs, then click **Save Provider**. Settings are stored locally in `data/settings.json` (git-ignored) and hot-reload without restarting.

## Standard Settings GUI

Open **Settings → Standard Settings** to configure:
- Web search provider (`duckduckgo` / `brave`) and API key
- Memory embeddings & auto-memory extraction
- Token/cost budget guards
- Scheduler options & workspace root
- Terminal tab toggle and host/port

## Update Notifications & One-Click Update

The UI checks the configured git remote (`origin`, or `upstream` if `origin` is unset):
- When newer commits are available, an **Update** notification pill appears in the top bar.
- Open **Settings → Updates** to inspect the changelog and click **Update Now** (runs a safe `git pull --ff-only` and refreshes `requirements.txt` if changed).

## Maintainer: Syncing from Upstream (`personal-agent`)

This repository tracks `upstream` (`https://github.com/civenz-035/personal-agent.git`).

```bash
# Check for new commits from the main repo
python scripts/sync_upstream.py --check

# Merge updates and bump VERSION (patch | minor | major)
python scripts/sync_upstream.py --merge --bump patch

# Verify and publish to noneit-agent users
python -m pytest -q
git push origin main
```

## Standalone Modules (Minimal Upstream Diff)

| File | Purpose |
|---|---|
| `VERSION` | Current release version |
| `app/api/routes/settings_providers.py` | Provider presets, masked reads, test connection & standard settings API |
| `app/core/updater.py` | Version checker & safe fast-forward updater |
| `app/api/routes/updates.py` | `/api/updates/status` and `/api/updates/apply` |
| `web/js/providers_ui.js` & `web/css/providers_ui.css` | GUI tabs & top-bar update notification |
| `scripts/sync_upstream.py` | Maintainer sync script |
| `install.bat` / `start.bat` / `install.sh` / `start.sh` | One-click installers & launchers |
