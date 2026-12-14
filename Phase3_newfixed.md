# Master Prompt: Implement Voice Feature (Phase 3) - Server STT/TTS + WhatsApp Voice Notes

You are implementing Phase 3 of the voice feature in this repo. Phases 1-2 (browser voice,
voice persona, settings voice_enabled and voice_gender, slash command) are done.
Read docs/voice_discovery.md first and follow existing conventions.

## Hard Rules
- Do NOT modify app/core/agent.py or the core agent loop. Voice lives in the channel/presentation layer.
- No new paid API keys. No secrets in code. New config via env vars, documented in .env.example.
- Never store audio permanently. Delete temp audio files after processing (use try/finally).
- Store transcripts in session history as normal user text (no audio, no special prefix).
- Tests must not call the network. Mock all STT/TTS providers.
- Work in steps. STOP after Step 0 and wait for my approval.

## Step 0 - Environment Check (READ-ONLY, then STOP)
Report on the Lightsail host (production):
- CPU, RAM, free disk, Python version, Docker availability, ffmpeg on PATH.
- Whether AWS credentials used by the Bedrock proxy could also call Amazon Transcribe (th-TH).
- Whether edge-tts can reach its endpoint from the host (one tiny test is allowed).
Then recommend ONE STT option with reasons:
  (a) Local Whisper sidecar (whisper.cpp server or faster-whisper in a separate Python 3.12
      venv or Docker container, HTTP API), pick model size based on RAM, or
  (b) Amazon Transcribe (th-TH) using existing AWS credentials.
Also list the exact install commands you plan to run. STOP and wait.

## Step 1 - Voice Service Layer (backend)
Create a package such as app/voice/:
- stt.py: STTProvider interface with transcribe(audio_bytes, mime_type, language="th") returning text.
  Implement the provider approved in Step 0. Select it by env var VOICE_STT_PROVIDER.
- tts.py: TTSProvider interface with synthesize(text, gender) returning audio bytes and mime type.
  Implement EdgeTTSProvider (th-TH-NiwatNeural = male, th-TH-PremwadeeNeural = female).
  Select it by env var VOICE_TTS_PROVIDER.
- audio.py: ffmpeg helpers (to 16kHz mono wav for STT if needed, to ogg/opus for WhatsApp).
- text_for_speech.py: reuse or port the markdown stripping from web/js/voice.js
  (strip code blocks, tables, URLs, markdown symbols) before TTS.
- Limits: max input audio 2 minutes or 10 MB, timeouts on every provider call,
  clear errors that never crash the channel.

## Step 2 - API Endpoints (ADMIN Bearer auth, same as existing routes)
- POST /api/voice/stt : multipart audio file, returns {"text": "..."}
- POST /api/voice/tts : {"text": "...", "gender": "male|female"}, returns audio bytes
- Register routes the same way existing routers are registered.

## Step 3 - WhatsApp Voice Notes
- Find where inbound audio is currently replaced with "[Voice message]" (all WhatsApp channels).
- For channels that can download media: download audio, transcribe, run the agent with the
  same voice system prompt used in Phase 2, then reply.
- Reply mode setting whatsapp_voice_reply: "voice" | "text" | "both" (default "both").
  Voice replies must be sent as a real voice note (ogg/opus, ptt=true in Baileys).
- If the agent hits awaiting_approval or a long tool or subagent run, send a short
  text notice so the user is not left waiting silently.
- If STT or TTS fails, fall back to a text reply explaining the problem briefly.
- For channels that cannot download or send audio, keep current behavior and log it.

## Step 4 - Web: Optional Server Voice
- Add setting voice_engine: "browser" | "server" (default "browser").
- When "server", web/js/voice.js uses /api/voice/tts for playback (sentence chunks, queued,
  stoppable for barge-in). This gives a real male Thai voice on Chrome.
- Keep browser STT as is in this phase unless trivial to switch.

## Step 5 - Settings, Commands, Docs, Tests
- Expose voice_engine and whatsapp_voice_reply in the Web UI settings and the existing slash command.
- Update .env.example and add docs/voice.md (setup, providers, troubleshooting).
- Unit tests: provider selection, markdown stripping, limits, WhatsApp audio flow with mocks,
  fallback on provider failure, temp file cleanup.
- Run python -m pytest and report results.

## Final Report
1. Files created/modified.
2. Install/deploy steps for Lightsail (exact commands, including systemd or Docker changes).
3. How to test: web server voice, WhatsApp voice note in, voice note out.
4. Known limitations.