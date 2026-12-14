# Master Prompt: Implement Web Voice Feature (Phase 1)

You are an expert AI implementation agent working on this personal agent repository.
Your task is to implement Phase 1 of the Web Voice feature (browser-based Speech-to-Text and Text-to-Speech)
with zero new external API keys, integrating cleanly with the existing vanilla JS frontend and FastAPI backend.

## Rules & Constraints
1. Work strictly step-by-step. Implement ONLY Phase 1 first, then STOP and report status. Do not proceed to Phase 2 until instructed.
2. READ-ONLY on core agent execution (`app/core/agent.py`). Do not modify the core agent loop.
3. Follow existing conventions (Bearer auth with ADMIN role, settings store in app/settings_store.py, vanilla JS in web/js/).
4. Every file created or modified must be correct, tested via `python -m pytest`, and clean.

---

## Phase 1 Specification: Browser Web Voice MVP

### Task 1: Backend Settings & Preferences (Voice Gender & Toggle)
- Modify `app/settings_store.py` (or equivalent settings model) to persist voice preferences:
  - `voice_gender`: string ("female" or "male", default "female")
  - `voice_enabled`: boolean (default true)
- Ensure settings are readable/writable via existing settings endpoints or add/update a settings route if needed.
- Add a slash command (e.g., in `app/commands/` or `data/commands/`) or ensure settings can be updated via existing command mechanisms.

### Task 2: Frontend Voice Module (`web/js/voice.js`)
Create `web/js/voice.js` implementing a robust browser Speech-to-Text and Text-to-Speech manager:
- **STT (SpeechRecognition):** Use `window.SpeechRecognition || window.webkitSpeechRecognition` with `lang = 'th-TH'`. Listen once when triggered by the user button, capture transcript, and feed it into the existing `submitPrompt()` or fetch flow.
- **TTS (speechSynthesis):** 
  - Strip markdown (code blocks, links, bold/italic symbols) before speaking so the voice reads natural Thai prose.
  - Implement a `Chunker` class to stream/split long agent responses into sentences so TTS can speak progressively as tokens arrive from `/api/agent/run/stream`.
  - Filter available browser voices by `v.lang.startsWith('th')` and match `voice_gender` (e.g., matching keywords like "Premwadee", "Female", or fallback to the first Thai voice for female; "Niwat", "Male", or secondary voice for male).
- **Control Button:** Add a floating or composer-adjacent voice button (`🎤 Voice`) in `web/index.html` or `web/js/app.js` that toggles listening mode (Idle -> Listening... -> Thinking... -> Speaking...).
- **Cancellation / Barge-in:** If the user clicks stop or starts speaking again, call `speechSynthesis.cancel()` and send a cancel request to `/agent/runs/{run_id}/cancel` using the active run's `run_id`.

### Task 3: Integration & Testing
- Include `js/voice.js` in `web/index.html`.
- Style the voice button neatly in `web/css/app.css`.
- Run tests (`python -m pytest`) to ensure no regressions.

When Phase 1 is fully implemented and verified, stop and report:
1. Files created/modified.
2. How to test it in browser over Tailscale.
3. Ready for Phase 2 approval.