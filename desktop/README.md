# NoneIT Desktop App

Electron desktop shell สำหรับ NoneIT Agent บน Windows, macOS และ Linux โดยจัดการรัน backend (Python + FastAPI) แบบ loopback ให้อัตโนมัติ พร้อม system tray, native menus, command palette, session windows และสองโหมดการเชื่อมต่อ:

- **Local mode (default):** รัน backend Python จาก repository นี้ให้อัตโนมัติ
- **Remote mode:** ข้าม backend ในเครื่อง แล้วเชื่อมต่อ NoneIT Agent server ที่รันอยู่บนอีกเครื่อง (เช่น home server ผ่าน Tailscale หรือ SSH tunnel)

- **App ID:** `th.noneit.agent`
- **Product Name:** `NoneIT Agent`
- **Deep-link scheme:** `noneit-agent://`
- **Packaging config:** `electron-builder.yml`

## Requirements

- Node.js 18 or newer (Node 24 is what the tests run on)
- Python 3.10+ with `requirements-dev.txt` installed (local mode only)

## 1. ติดตั้งและรันแบบ Dev

```bash
npm --prefix desktop ci
npm --prefix desktop start
```

`start` launches Electron and boots the app in local mode. On first run the start page
shows backend progress; once the backend answers `/api/health` the normal UI loads.
ในโหมด dev ตัวแอปจะใช้โฟลเดอร์โปรเจกต์ปัจจุบันเป็น root ของ backend เว้นแต่จะกำหนด `PAR_PROJECT_DIR`

## Remote server mode

You can point the desktop app at a server that is already running NoneIT Agent.

1. On the remote server, start the agent as usual (`uvicorn app.main:app --host ...`)
   and make sure the port is reachable from this computer.
2. In the desktop app open **Help → ตั้งค่าการเชื่อมต่อเซิร์ฟเวอร์…** (or the command
   palette item with the same title), or click **เชื่อมต่อเซิร์ฟเวอร์ระยะไกล…** on the
   start page.
3. Choose **เซิร์ฟเวอร์ระยะไกล (remote)**, enter the URL (for example
   `https://agent.example.com` or `http://100.64.0.5:8137`) and, if the server requires
   one, the access token (`PAR_API_TOKEN` / read-only token on the server).
4. Click **ทดสอบการเชื่อมต่อ** to run `GET <url>/api/health`, then **บันทึกแล้วเชื่อมต่อ**.

In remote mode the app never spawns the local Python backend. It loads the remote UI
from the configured origin, sends `Authorization: Bearer <token>` only to that origin,
and scopes the Content Security Policy and permission prompts to it.

### URL rules

- A URL without a scheme gets `http://` when the host is `localhost`, `127.0.0.1` or a
  private/LAN address, and `https://` otherwise.
- Only `http://` and `https://` are accepted. Trailing slashes are removed; URLs with
  embedded credentials, a query string or a fragment are rejected.
- Plain `http://` to a public host is allowed but flagged insecure in the settings dialog.
  Use HTTPS or a private tunnel (Tailscale, SSH) for anything outside your LAN.

### Token storage

The token is stored in the app's user-data folder (`connection-token`, file mode `0600`)
and encrypted with Electron `safeStorage` when the OS keyring is available. If
`safeStorage` is unavailable the file is stored base64-encoded and the settings dialog
shows that encryption is not available. The token is never sent to the page, never
written to logs and never returned by the config IPC API (only `hasToken`).

### Switching back

Choose **เซิร์ฟเวอร์ในเครื่อง (local)** in the same dialog, or click
**กลับไปใช้เซิร์ฟเวอร์ในเครื่อง** on a remote error screen. The saved remote URL and token
are kept so you can switch back in one click.

### Headless / testing override

Set `PAR_REMOTE_URL` before launching to force remote mode for that run:

```bash
PAR_REMOTE_URL=http://127.0.0.1:8137 npm --prefix desktop start
```

The value is validated with the same rules; an invalid value is ignored.

## 2. ตรวจสอบและรัน Test

```bash
npm --prefix desktop run check
npm --prefix desktop test
```

> หมายเหตุบน Windows: รัน `npm --prefix desktop test` และ `python -m pytest -q` โดยตรง (หลีกเลี่ยง script ที่อ้างถึง `.venv/bin/python`)

## 3. Build ตัวติดตั้ง (Installer)

ไฟล์ทั้งหมดจะถูกสร้างไว้ที่ `desktop/release/` (gitignored)

| OS | คำสั่ง | ไฟล์ที่ได้ |
|---|---|---|
| **Windows (NSIS Installer)** | `npm --prefix desktop run dist:win` | `NoneIT-Agent-Setup-<version>.exe` (x64, เลือกโฟลเดอร์ได้, สร้าง shortcut Desktop + Start Menu) |
| **Windows (Unpacked ทดสอบ)** | `npm --prefix desktop run dist:dir` | `win-unpacked/` |
| **macOS** *(build บน Mac เท่านั้น)* | `npm --prefix desktop run dist:mac` | `.dmg` และ `.zip` (`arm64` / `x64`) |
| **Linux** *(แนะนำ build บน Linux)* | `npm --prefix desktop run dist:linux` | `.AppImage` และ `.deb` |

Build resources ที่ต้องมีอยู่ใน `desktop/build/`: `icon.ico`, `icon.png`, `icons/`, `entitlements.mac.plist`

โลโก้ต้นทางอยู่ที่ `assets/brand/logo.png` — รัน `python scripts/make_logo_assets.py` เพื่อสร้างไอคอนใหม่ทั้ง web, desktop และ mobile (หรือ `python desktop/scripts/make-icons.py`)

### อัปเดตเวอร์ชันก่อน Build
แก้ค่า `version` ใน `desktop/package.json` จากนั้นรันคำสั่ง `dist:*` ที่ต้องการ

## Configuration files

Settings are stored in Electron's `userData` directory (`config.json` via
`DesktopConfigStore`):

| Key | Meaning |
|---|---|
| `connectionMode` | `"local"` or `"remote"` |
| `remoteServerUrl` | Normalized remote URL |
| `windowState`, `sessionHistory`, `density`, ... | Window and UI preferences |

## 4. Environment Variables ที่รองรับ

| ตัวแปร | หน้าที่ |
|---|---|
| `PAR_PROJECT_DIR` | กำหนดโฟลเดอร์ runtime ของ NoneIT Agent (ต้องมี `app/main.py` และ `web/index.html`) |
| `PAR_PYTHON` | กำหนด path ของ Python interpreter ที่จะใช้รัน backend |
| `PAR_REMOTE_URL` | บังคับเปิดโหมด remote สำหรับรอบนั้น (ตรวจ URL ด้วยกฎเดียวกับหน้าตั้งค่า) |

## 5. ข้อควรรู้ / ข้อจำกัด

- **การแพ็กไฟล์:** `extraResources` จะคัดลอก `app/`, `web/`, `skills/`, `requirements*.txt` ไปไว้ที่ `resources/agent` แล้ว seed ไปยัง `userData/agent` ตอนเปิดครั้งแรก เพื่อให้ฐานข้อมูล SQLite และ `prompts/` เขียนได้
- **Python runtime:** ตัว installer **ยังไม่ได้ฝัง Python มาในตัว** — เครื่องปลายทางต้องมี Python 3.10+ และติดตั้ง `requirements.txt` แล้ว
- **Code signing:** build ปัจจุบันเป็นแบบ **unsigned** บน Windows จะขึ้นเตือน SmartScreen และบน macOS ต้องตั้งค่า Apple Developer certificate + notarization ก่อนแจกจ่ายภายนอก
- **Uninstall:** `deleteAppDataOnUninstall: false` เพื่อไม่ให้ลบข้อมูลใน `userData` ของผู้ใช้โดยอัตโนมัติ

## Troubleshooting

- **"เชื่อมต่อเซิร์ฟเวอร์ระยะไกลไม่สำเร็จ" with 401/403:** the token is missing, wrong or
  read-only where an admin token is needed. Open **แก้ไข URL / โทเค็น**, re-enter the token
  and test again.
- **Connection refused / timeout:** check that the server is listening on an address the
  desktop machine can reach (`APP_HOST=0.0.0.0` or the Tailscale IP), the firewall allows
  the port, and the URL includes the port when it is not 80/443.
- **Invalid URL error:** include the scheme or use a host without credentials or query
  parameters; see URL rules above.
- **App opens the wrong server after changing settings:** saving a new connection reloads
  the start page and re-checks `/api/health`; if the server is still down the error panel
  offers Retry, Edit URL & token, and Switch to local.
- **Local mode will not start:** run `python -m uvicorn app.main:app --port 8137` from the
  repo root manually to see the backend error, then restart the desktop app.
