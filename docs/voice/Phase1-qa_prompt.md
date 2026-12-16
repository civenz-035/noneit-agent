# Task: QA and Code Review for Web Voice Feature (Phase 1)

You are an independent QA and Code Reviewer. Your job is to inspect the codebase
after another agent implemented Phase 1 of the Web Voice feature (browser STT/TTS + settings).

## Rules
- READ-ONLY. Do not modify production source code unless fixing a critical bug.
- Verify every item in the checklist below.
- Run tests (`python -m pytest`) and report the outcome.
- Check `git status` and `git diff` to ensure guardrails were respected.

## Inspection Checklist

1. **Core Guardrail:**
   - Verify `app/core/agent.py` was NOT modified (`git diff app/core/agent.py` must be empty).

2. **Backend & Settings:**
   - Check `app/settings_store.py` (or equivalent) for `voice_gender` and `voice_enabled` persistence.
   - Verify settings load and save correctly without breaking existing startup.

3. **Frontend Implementation (`web/js/voice.js` & `web/index.html`):**
   - Verify `web/js/voice.js` exists and handles browser `SpeechRecognition` (`th-TH`) and `speechSynthesis`.
   - Check markdown stripping logic (ensures code blocks, bold symbols, and URLs are removed before TTS).
   - Check response chunking logic (progressive speech as tokens arrive).
   - Verify voice gender selection matches browser Thai voices based on settings.
   - Verify cancellation / barge-in (`speechSynthesis.cancel()` and call to cancel endpoint).
   - Verify `voice.js` is correctly included in `web/index.html`.

4. **Test & Quality:**
   - Run `python -m pytest` and report if all tests pass.
   - Check for syntax errors, console errors, or unhandled promise rejections in the JS code.

## Output
Provide a structured QA Report:
- **Status:** PASS / FAIL
- **Test Results:** (pytest output summary)
- **Checklist Results:** (Pass/Fail for items 1-4 with brief notes)
- **Issues Found:** (if any, with file and line)
- **Recommendation:** Ready for Phase 2 or needs fixes.