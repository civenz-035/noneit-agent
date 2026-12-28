# NoneIT Agent — Mobile App

Expo / React Native client สำหรับเชื่อมต่อกับ NoneIT Agent backend (Connect server, รายการแชท, streaming chat, approvals และ settings)

- **Name:** `NoneIT Agent`
- **Slug:** `noneit-agent-mobile`
- **Bundle ID / Package:** `ai.noneit.agent`
- **Deep-link scheme:** `noneit`
- **Config:** `app.json`

> โปรเจกต์นี้ใช้ Continuous Native Generation (ไม่มีโฟลเดอร์ `ios/` และ `android/` ใน repo) ให้ตั้งค่า native ผ่าน `app.json` และ config plugins เท่านั้น
>
> **Android HTTP (LAN/Tailscale):** `app.json` เปิด `usesCleartextTraffic` ผ่าน `expo-build-properties` เพื่อให้เชื่อมต่อ server `http://` ในวง LAN หรือ Tailscale ได้ ต้อง build ตัวติดตั้งใหม่หลังแก้ `app.json`

---

## 1. ติดตั้งและรันแบบ Dev

```bash
cd mobile
npm ci
npx expo start
```

หรือเปิดแยกตามแพลตฟอร์ม:

```bash
npm run android
npm run ios
npm run web
```

---

## 2. ตรวจสอบและรัน Test

```bash
npm --prefix mobile run typecheck
npm --prefix mobile test -- --ci
```

---

## 3. Export เป็น Web App (เสิร์ฟผ่าน Backend ที่ `/mobile/`)

```bash
cd mobile
npx expo export --platform web
```

จะได้โฟลเดอร์ `mobile/dist/` (base path `/mobile`, gitignored) และ FastAPI ใน `app/main.py` จะเสิร์ฟให้อัตโนมัติที่ `http://<host>:<port>/mobile/`

> ถ้าเรียก `/api` ข้าม origin จาก Expo web dev server ให้ตั้งค่า `CORS_ALLOW_ORIGINS` ใน `.env` ของ backend (native iOS/Android ไม่ใช้ CORS)

> ช่อง server address จะตัด `?query` และ `#hash` ที่ติดมาจาก address bar ทิ้งอัตโนมัติ (เช่น `/ui/?token=...` กลายเป็น base URL ของ server)

---

## 4. Build ตัวติดตั้ง (Android APK/AAB & iOS IPA)

ใช้ **EAS Build** เพื่อ build ใน cloud โดยไม่ต้องติดตั้ง Xcode หรือ Android Studio ในเครื่อง:

```bash
cd mobile
npm install -g eas-cli
eas login
eas build:configure
```

> ปัจจุบันยังไม่มี `mobile/eas.json` ใน repo — คำสั่ง `eas build:configure` จะสร้างไฟล์ให้ก่อนสั่ง build

### คำสั่ง Build

| เป้าหมาย | คำสั่ง | หมายเหตุ |
|---|---|---|
| **Android APK (ติดตั้งเอง)** | `npx eas-cli@latest build -p android --profile preview` | สำหรับทดสอบ/แจกติดตั้งตรง |
| **Android AAB (Play Store)** | `npx eas-cli@latest build -p android --profile production` | สำหรับอัปโหลดขึ้น Google Play |
| **iOS IPA (TestFlight / App Store)** | `npx eas-cli@latest build -p ios --profile production` | ต้องมีบัญชี Apple Developer |

### อัปเดตเวอร์ชันก่อน Build
แก้ค่า `expo.version` ใน `mobile/app.json`

---

## 5. โครงสร้างหลัก

- `src/app/` — หน้าจอทั้งหมด (Expo Router): `_layout.tsx`, `index.tsx`, `chat/[id].tsx`, `connect.tsx`, `settings.tsx`
- `src/components/` — `composer.tsx`, `message-bubble.tsx`, `approval-card.tsx`, `markdown-view.tsx`, `ui.tsx`
- `src/lib/` — API client, SSE streaming, chat reducer, secure storage
- `tests/` — Jest unit tests (`sse`, `config`, `client`, `reducer`, `stream`)
