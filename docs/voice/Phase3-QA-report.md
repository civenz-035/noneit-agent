# QA Report — Voice Phase 3 (Server STT/TTS + WhatsApp Voice Notes)

- วันที่ตรวจ: 2026-12-15
- ผู้ตรวจ: Cupid (QA)
- โค้ดที่ตรวจ: working tree ของ `personal-agent` (ฐาน commit `00fb7da`, **ยังไม่ commit Phase 3**)
- สภาพแวดล้อม: Windows dev box, Python 3.9 (system) + `.venv` 3.14, ffmpeg 8.1, Chrome จริง
- ยังไม่ได้ deploy ขึ้น `dice-lab` — พฤติกรรมบน production ยังเป็น unverified

## TL;DR สำหรับคนแก้

ผลรวม **ไม่ผ่าน** — มี 3 ตัวบล็อกระดับ P0 ที่ทำให้ฟีเจอร์เสียงพังจริงบน production
และ 1 บั๊ก P1 ที่ผู้ใช้จะเจอทันทีในเว็บ

| # | ระดับ | ปัญหา | ไฟล์ |
|---|---|---|---|
| 1 | **P0** | adapter/เน็ตพังแล้ว exception หลุดออกจาก `handle_message` → webhook 500 ไม่มี fallback text (ทั้งขาเข้าและขาออก) | `app/channels/base.py:131`, `app/channels/base.py:139`, `app/channels/voice_notes.py:55` |
| 2 | **P0** | WhatsApp ส่ง mime `audio/ogg; codecs=opus` แต่โค้ดเทียบ mime แบบตรงตัว → ต้องใช้ ffmpeg → dice-lab ไม่มี ffmpeg → voice note เข้าทุกอันตอบ text error | `app/voice/stt.py:129` |
| 3 | **P0** | ไม่มี ffmpeg → TTS คืน MP3 แต่ adapter ฝัง `audio/ogg` + `ptt=true` → ไฟล์ mislabel (เสี่ยงเล่นไม่ได้/ไม่ขึ้นเป็น voice note) | `app/channels/voice_notes.py:70`, `app/channels/baileys.py:165`, `app/channels/whatsapp.py:242` |
| 4 | **P1** | barge-in ตัดเสียง server TTS แล้วเสียงเบราว์เซอร์กลับมาอ่านประโยคเดิมต่อ | `web/js/voice.js:308-310` |
| 5 | P1 | สเปคที่ยังไม่ครบ: โหมด `both`, default `both`, `docs/voice.md`, ปุ่มตั้งค่าใน Web UI | ดูหัวข้อ "สเปคที่ไม่ตรง" |
| 6 | P2 | edge-tts ล้มเป็นครั้งคราว (ยิง 8 ครั้ง ล้ม 2) และไม่มี retry | `app/voice/tts.py` |

## สิ่งที่ผ่านแล้ว (อย่าเผลอทำพัง)

- `app/core/agent.py` ไม่ถูกแก้ (`git diff` = 0 บรรทัด) — ผ่าน guardrail
- ไม่มี secret ฝังในโค้ดใหม่
- Auth: `/api/voice/stt` และ `/api/voice/tts` เป็น ADMIN เท่านั้น (ไม่มี token 401, READER 403)
- STT: อัปโหลด Ogg/Opus จริง → แปลง 16k mono → เรียก whisper-compatible endpoint → ได้ข้อความ 200
- TTS: สังเคราะห์จริงได้ทั้ง `th-TH-PremwadeeNeural` (female) และ `th-TH-NiwatNeural` (male) เป็น MP3 ที่เล่นได้ (ffprobe ผ่าน)
- Temp cleanup: เทียบ `%TEMP%` ก่อน/หลังแปลงเสียง = ไม่มีไฟล์ค้าง; `data/` ไม่มีไฟล์เสียงเลย
- Transcript ถูกเก็บเป็นข้อความธรรมดา ไม่มี audio/prefix ใน history
- `tests/` ไม่ยิงเน็ตจริง (httpx.MockTransport + monkeypatch), `npm run build` ของ gateway ผ่าน

## รายละเอียดบั๊ก + วิธีพิสูจน์ + แนวทางแก้

### P0-1 Fallback ไม่ครอบคลุมความล้มเหลวของ adapter / เครือข่าย

**อาการ**
- ตอบกลับโหมดเสียง: Graph API อัปโหลดมีเดียตอบ 4xx/5xx → `httpx.HTTPStatusError` หลุดออกจาก `handle_message` → webhook 500 และ **ไม่มีการส่ง text แทน**
- รับเสียง: ดาวน์โหลดมีเดียจาก Graph API ล้ม (401/404/เน็ตหลุด) → exception หลุดแบบเดียวกัน ไม่ตอบ "ฟังไม่สำเร็จ" ให้ผู้ใช้

**สาเหตุ**
- `app/channels/base.py:123-133` (`_send_voice`) ดัก `VoiceError` เฉพาะตอนเรียก `voice_reply_audio` แต่ `adapter.send_voice_note(...)` (บรรทัด 131) ไม่มี try/except
- `app/channels/base.py:137-139` ดัก `VoiceError` เฉพาะ `transcribe_inbound_voice` แต่ `VoiceWhatsAppAdapter.fetch_voice_note` (`app/channels/whatsapp.py:171`) ใช้ `raise_for_status()` → โยน `httpx.HTTPStatusError` ออกมา (`app/channels/voice_notes.py:55`)

**Repro (ใช้ได้เลย)**
```python
# วางใน tests/test_voice_server.py หรือไฟล์ QA แยก
class _RaisingAdapter(_VoiceAdapter):
    async def send_voice_note(self, chat_id, audio, reply_to_message_id=None):
        req = httpx.Request("POST", "https://x/media")
        raise httpx.HTTPStatusError("400", request=req, response=httpx.Response(400, request=req))

# ตั้ง VOICE_WHATSAPP_REPLY=voice, patch transcribe/voice_reply_audio/BedrockMantleProvider
# แล้ว assert ว่าได้ text 1 ข้อความและไม่ raise
```
ผมรันแล้ว: `HTTPStatusError` หลุดที่ `app/channels/base.py:316` (เทสต์ล้ม) และเคส `fetch_voice_note` ก็หลุดที่ `base.py:139`

**แนวทางแก้**
- ครอบ `adapter.send_voice_note` ด้วย `try/except Exception` → คืน `False` เพื่อให้ caller ตกไป `_send_reply`
- ครอบ `fetch_voice_note` (หรือใน `inbound_voice_bytes`) แปลง `httpx.HTTPError` เป็น `VoiceError` เพื่อให้ผู้ใช้ได้ข้อความ "ฟังข้อความเสียงไม่สำเร็จ"
- เพิ่มเทสต์ 2 เคสนี้ (ตอนนี้ยังไม่มี)

---

### P0-2 mime จาก WhatsApp มี `; codecs=opus` → ต้องพึ่ง ffmpeg

**อาการ**
บน production (dice-lab ไม่มี ffmpeg) voice note เข้าทุกอันจะตอบข้อความ
`ฟังข้อความเสียงไม่สำเร็จ: ไม่พบ ffmpeg บนเครื่องนี้`

**สาเหตุ**
- `app/voice/stt.py:129` ใช้ `MEDIA_FORMATS.get(mime_type.lower())` แบบตรงตัว
- Cloud API ส่ง `audio.mime_type = "audio/ogg; codecs=opus"` และ `whatsapp.py:125` เก็บค่าดิบไว้
- เมื่อไม่ match → `to_wav_16k_mono()` → `require_ffmpeg()` → 503

**พิสูจน์**
```python
TranscribeProvider(bucket="b").transcribe(ogg_bytes, "audio/ogg; codecs=opus", "th")
# -> VoiceError: ไม่พบ ffmpeg บนเครื่องนี้
```
(ถ้ามี ffmpeg จะ "ผ่าน" แต่แปลง WAV ฟรี ๆ ทั้งที่ Transcribe รับ ogg ได้อยู่แล้ว)

**แนวทางแก้**
- Normalize mime ก่อน lookup: `mime.split(";")[0].strip().lower()`
- เพิ่ม mapping `audio/ogg` ให้ครอบ `codecs=opus` (และ mime อื่นที่มี parameter)
- เพิ่มเทสต์ mime แบบมี parameter

---

### P0-3 ข้อความเสียงออก mislabel เมื่อไม่มี ffmpeg

**อาการ**
`voice_reply_audio()` คืน MP3 (`audio/mpeg`) แต่ adapter ประกาศเป็น Ogg เสมอ
→ Cloud API อัปโหลด `type=audio/ogg`, ไฟล์ชื่อ `reply.ogg` โดยเนื้อในเป็น MP3
→ Baileys ส่ง `mimetype: audio/ogg` + `ptt: true` โดยเนื้อในเป็น MP3
ผลคือ voice note อาจเล่นไม่ได้ หรือไม่ขึ้นเป็น bubble ไมค์ (ขึ้นเป็นไฟล์เพลง)

**สาเหตุ**
- `app/channels/voice_notes.py:70-75`: ถ้าไม่มี ffmpeg จะคืน `(mp3, "audio/mpeg")`
- `app/channels/base.py:128` ทิ้ง mime (`audio_bytes, _mime = ...`)
- `app/channels/baileys.py:165` ฝัง `"mimetype": "audio/ogg"`
- `app/channels/whatsapp.py:242-243` ฝัง `type=audio/ogg`, `reply.ogg`

**แนวทางแก้ (เลือกอย่างใดอย่างหนึ่ง)**
1. ส่ง mime ที่ได้จริงลง adapter แล้วให้ adapter ใช้ค่านั้น (และถ้าไม่ใช่ ogg/opus ในโหมด voice → fallback text พร้อมบอกสาเหตุ), หรือ
2. บังคับให้ reply mode `voice` ต้องมี ffmpeg: ถ้าแปลง ogg ไม่ได้ → `_send_voice` คืน `False` → ตอบ text แทน
และต้องแก้ deploy ให้ติดตั้ง ffmpeg (ดูหัวข้อ Production)

---

### P1-4 Barge-in แล้วเสียงกลับมาพูดต่อ

**อาการ**
`VOICE_WEB_ENGINE=server`: ระหว่างที่เสียงพูดอยู่ ผู้ใช้กด mic เพื่อตัด → UI กลับเป็น idle แต่เสียงเบราว์เซอร์เริ่มอ่านประโยคเดิมต่อ (เพราะ fetch ถูก abort แล้วเข้า `.catch`)

**สาเหตุ**
`web/js/voice.js:307-312`
```js
this.speakServer(text).catch(() => {
  this.notify(...);
  if (this.supportedTts) this.speakBrowser(text);  // <-- ถูกเรียกแม้ผู้ใช้กดตัด
  else this.finishSpeech(text);
});
```
`stopSpeech()` set `mutedRun`/abort แต่ `speakBrowser` ไม่เช็ค `mutedRun` หรือ state

**พิสูจน์ (Chrome จริง ผ่าน browse)**
```
ระหว่างพูด: {state:"speaking", browserSpoken:0}
กด toggle เพื่อตัด: {state:"idle", browserSpoken:1}   // เสียงเบราว์เซอร์ถูกเรียก 1 ครั้ง
```

**แนวทางแก้**
- ใน `.catch` เช็ค `if (this.mutedRun || error.name === "AbortError") return;` ก่อน fallback
- เพิ่มเทสต์/ตรวจ manual: ตัดเสียงกลางประโยคแล้วต้องไม่มีเสียงใดเริ่มใหม่

---

### P1-5 สเปคที่ไม่ตรง

| สเปค (`Phase3_newfixed.md`) | ที่ทำจริง |
|---|---|
| `whatsapp_voice_reply`: `voice\|text\|both` default `both` | มีแต่ `text\|voice` default `text` (`app/settings_store.py:20`, `app/config.py:139`) |
| Expose `voice_engine` / `whatsapp_voice_reply` ใน Web UI settings | API มี (`/api/settings/voice`) และ `/voice` สั่งได้ แต่ dropdown Settings ใน UI ไม่มีรายการเสียง |
| เพิ่ม `docs/voice.md` | ไม่มีไฟล์ (มีแค่ `docs/voice_discovery.txt`) |
| `awaiting_approval` → ส่ง "ข้อความสั้น" | โหมดเสียงอ่านข้อความ approval เป็นเสียง (`base.py:300-310`) |
| เทสต์: temp cleanup | ไม่มีเทสต์ (ตรวจ manual ผ่าน) |

### P2-6 edge-tts ไม่เสถียร

- ยิงผ่าน HTTP 8 ครั้ง: 2 ครั้งแรกได้ 502 (`ConnectionClosedBeforeAudio`), 6 ครั้งถัดมาผ่านหมด
- ยังไม่มี retry/backoff ใน `EdgeTTSProvider`
- ต้องไปทดสอบจาก dice-lab จริงว่า edge-tts ออกเน็ตได้ (Step 0 ของสเปคยังไม่ได้ทำ)

## Production / Deploy checklist (ยังไม่ได้ทำ)

`ssh dice-lab` ตรวจแล้ว:
- **ไม่มี ffmpeg** (`command -v ffmpeg` → ไม่พบ)
- `.venv` ยังไม่มี `edge-tts` / `boto3` (deploy จะ `pip install -r requirements.txt` ให้)
- ยังไม่มี `VOICE_TRANSCRIBE_BUCKET` / `VOICE_AWS_REGION`
- Python 3.12.3

ต้องเพิ่ม/ยืนยันก่อน deploy:
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg   # voice note ออก + mime แปลก ๆ
# .env: VOICE_STT_PROVIDER, VOICE_TRANSCRIBE_BUCKET, VOICE_AWS_REGION,
#       VOICE_TTS_PROVIDER=edge, VOICE_WEB_ENGINE, VOICE_WHATSAPP_REPLY
```
และตรวจว่า credentials ที่ Bedrock proxy ใช้ เรียก Transcribe `th-TH` ได้จริง

## วิธีรัน QA ซ้ำ (สำหรับรอบถัดไป)

```bash
# 1) เทสต์ทั้งชุด (Windows baseline 244 passed)
python -m pytest -q

# 2) gateway ต้องคอมไพล์
cd whatsapp-gateway && npm run build

# 3) auth matrix + สเปค API (ต้องมี ffmpeg และ edge-tts ใน env ที่รัน)
python -m uvicorn app.main:app --host 127.0.0.1 --port 8137
#   POST /api/voice/tts  ไม่มี token -> 401, READER -> 403, ADMIN -> 200 audio/mpeg
#   POST /api/voice/stt  อัปโหลด .ogg -> {"text": "..."}

# 4) เคสที่ต้องมีเทสต์ใหม่
#   - adapter ส่ง voice note ล้ม (HTTP 4xx) -> ต้องได้ text fallback
#   - ดาวน์โหลด voice note ล้ม (HTTP 401) -> ต้องได้ข้อความ "ฟังไม่สำเร็จ"
#   - mime "audio/ogg; codecs=opus" -> ต้องไม่เรียก ffmpeg
#   - ไม่มี ffmpeg -> voice mode ต้องไม่ส่งไฟล์ mislabel
#   - temp cleanup หลัง to_wav / to_ogg / transcribe
```

## เกณฑ์ "ผ่าน" สำหรับ QA รอบหน้า

- [ ] P0-1: adapter/เน็ตพังทุกจุด → ได้ text fallback และ webhook ไม่ 500 (มีเทสต์)
- [ ] P0-2: `audio/ogg; codecs=opus` ถอดเสียงได้โดยไม่ต้องมี ffmpeg (มีเทสต์)
- [ ] P0-3: ไม่มี ffmpeg แล้วต้องไม่ส่งไฟล์ mislabel (fallback text หรือ mime ถูกต้อง)
- [ ] P1-4: กดตัดเสียงกลางประโยคแล้วไม่มีเสียงใหม่เริ่ม (ทดสอบใน Chrome)
- [ ] โหมด `both` + default ตรงสเปค, `docs/voice.md` มี, UI ตั้งค่าได้
- [ ] `python -m pytest -q` เขียวทั้ง Windows และ dice-lab, ไม่ยิงเน็ต
- [ ] ทดสอบ voice note จริงกับ Android **และ** iPhone (คนละเครื่อง) แล้วเล่นได้
- [ ] ไม่มีไฟล์เสียงค้างใน `data/` หรือ temp หลังทดสอบ

## หมายเหตุของผู้ตรวจ

- ระหว่าง QA ผมติดตั้ง `edge-tts`, `boto3`, `python-multipart` ลง `.venv` ของเครื่อง dev เพื่อทดสอบจริง (ไม่ได้แก้ source และไม่ได้ commit)
- ไฟล์ทดสอบชั่วคราวถูกลบแล้ว; working tree ไม่มีการแก้ไขจาก QA
- ไฟล์ค้างในโฟลเดอร์ (ไม่เกี่ยวกับ QA): `Phase3-master_prompt.md` (เอกสาร Phase 2 เก่า), `web/package.json` (ตั้งใจใส่ marker ESM)
- ข้อ "เล่นได้ทั้ง Android/iPhone" ยัง **unverified** เพราะไม่มี WhatsApp session/มือถือในเครื่องทดสอบ
