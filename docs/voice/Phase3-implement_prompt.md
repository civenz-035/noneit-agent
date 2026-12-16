# Master Prompt: Implement Web Voice Feature (Phase 2)

You are an expert AI implementation agent working on this personal agent repository.
Your task is to implement Phase 2 of the Web Voice feature, focusing on conversational persona tuning
and UI/UX polish for the browser-based voice mode.

## Rules & Constraints
1. Work strictly within Phase 2 scope. Do not touch `app/core/agent.py`.
2. Follow existing conventions (Bearer auth with ADMIN role, vanilla JS in web/js/).
3. Ensure all changes are clean and tested via `python -m pytest`.

---

## Phase 2 Specification: Voice Persona & UI Polish

### Task 1: Voice Persona & System Prompt Injection
- When a user sends a prompt via Voice Mode, pass a tailored `system_prompt` (or append to the existing request payload) in `AgentRunRequest` to instruct the agent:
  - Keep answers concise, direct, and conversational (suitable for speech).
  - Avoid markdown tables, long bullet lists, code blocks, or raw URLs unless explicitly asked.
  - End responses naturally with polite Thai conversational phrasing (e.g., ครับ/ค่ะ).
- Ensure the base system prompt is preserved or cleanly merged.

### Task 2: Voice UI State & Visual Feedback
- Enhance `web/js/voice.js` and `web/css/app.css` to provide clear, delightful visual indicators for each state:
  - **Idle:** Normal Voice button.
  - **Listening:** Pulsing animation or red/active color, showing "กำลังฟัง..." (Listening...).
  - **Thinking:** Spinner or "กำลังคิด..." (Thinking...) while waiting for the first token.
  - **Speaking:** Audio wave icon or glowing effect, showing "กำลังพูด..." (Speaking...) while TTS is active.
- Handle browser SpeechRecognition errors gracefully (e.g., `no-speech`, `not-allowed`) with a friendly spoken or visual alert instead of breaking the loop.

### Task 3: Integration & Verification
- Verify settings (`voice_enabled`, `voice_gender`) saved in Phase 1 correctly apply to voice selection and activation.
- Run tests (`python -m pytest`) to ensure no regressions.

When Phase 2 is fully implemented and verified, stop and report:
1. Files modified/created.
2. Summary of persona adjustments and UI enhancements.
3. Ready for Phase 3 (Server STT / WhatsApp voice notes) preview.