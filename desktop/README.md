# NoneIT Agent — Desktop App

Electron desktop shell สำหรับรัน NoneIT Agent บน Windows, macOS และ Linux โดยจัดการรัน backend (Python + FastAPI) แบบ loopback ให้อัตโนมัติ

- **App ID:** `th.noneit.agent`
- **Product Name:** `NoneIT Agent`
- **Deep-link scheme:** `noneit-agent://`
- **Packaging config:** `electron-builder.yml`

---

## 1. ติดตั้งและรันแบบ Dev

```bash
npm --prefix desktop ci
npm --prefix desktop start
```

> ในโหมด dev ตัวแอปจะใช้โฟลเดอร์โปรเจกต์ปัจจุบันเป็น root ของ backend เว้นแต่จะกำหนด `PAR_PROJECT_DIR`

---

## 2. ตรวจสอบและรัน Test

```bash
npm --prefix desktop run check
npm --prefix desktop test
```

> หมายเหตุบน Windows: รัน `npm --prefix desktop test` และ `python -m pytest -q` โดยตรง (หลีกเลี่ยง script ที่อ้างถึง `.venv/bin/python`)

---

## 3. Build ตัวติดตั้ง (Installer)

ไฟล์ทั้งหมดจะถูกสร้างไว้ที่ `desktop/release/` (gitignored)

| OS | คำสั่ง | ไฟล์ที่ได้ |
|---|---|---|
| **Windows (NSIS Installer)** | `npm --prefix desktop run dist:win` | `NoneIT-Agent-Setup-<version>.exe` (x64, เลือกโฟลเดอร์ได้, สร้าง shortcut Desktop + Start Menu) |
| **Windows (Unpacked ทดสอบ)** | `npm --prefix desktop run dist:dir` | `win-unpacked/` |
| **macOS** *(build บน Mac เท่านั้น)* | `npm --prefix desktop run dist:mac` | `.dmg` และ `.zip` (`arm64` / `x64`) |
| **Linux** *(แนะนำ build บน Linux)* | `npm --prefix desktop run dist:linux` | `.AppImage` และ `.deb` |

Build resources ที่ต้องมีอยู่ใน `desktop/build/`: `icon.ico`, `icon.png`, `icons/`, `entitlements.mac.plist`

### อัปเดตเวอร์ชันก่อน Build
แก้ค่า `version` ใน `desktop/package.json` จากนั้นรันคำสั่ง `dist:*` ที่ต้องการ

---

## 4. Environment Variables ที่รองรับ

| ตัวแปร | หน้าที่ |
|---|---|
| `PAR_PROJECT_DIR` | กำหนดโฟลเดอร์ runtime ของ NoneIT Agent (ต้องมี `app/main.py` และ `web/index.html`) |
| `PAR_PYTHON` | กำหนด path ของ Python interpreter ที่จะใช้รัน backend |

---

## 5. ข้อควรรู้ / ข้อจำกัด

- **การแพ็กไฟล์:** `extraResources` จะคัดลอก `app/`, `web/`, `skills/`, `requirements*.txt` ไปไว้ที่ `resources/agent` แล้ว seed ไปยัง `userData/agent` ตอนเปิดครั้งแรก เพื่อให้ฐานข้อมูล SQLite และ `prompts/` เขียนได้
- **Python runtime:** ตัว installer **ยังไม่ได้ฝัง Python มาในตัว** — เครื่องปลายทางต้องมี Python 3.10+ และติดตั้ง `requirements.txt` แล้ว
- **Code signing:** build ปัจจุบันเป็นแบบ **unsigned** บน Windows จะขึ้นเตือน SmartScreen และบน macOS ต้องตั้งค่า Apple Developer certificate + notarization ก่อนแจกจ่ายภายนอก
- **Uninstall:** `deleteAppDataOnUninstall: false` เพื่อไม่ให้ลบข้อมูลใน `userData` ของผู้ใช้โดยอัตโนมัติ
