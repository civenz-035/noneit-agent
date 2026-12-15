"""Voice feature: speech-to-text, text-to-speech and audio helpers.

Entry points for the rest of the app:

* :func:`transcribe_audio` — clip bytes in, transcript out.
* :func:`synthesize_speech` — text in, spoken audio out.
* :func:`text_for_speech` — strips markdown/URLs/emoji before speaking.
* :class:`VoiceError` — the one failure type callers handle.
"""
from __future__ import annotations

from app.voice.limits import (
    DEFAULT_LANGUAGE,
    MAX_AUDIO_BYTES,
    MAX_AUDIO_SECONDS,
    MAX_TTS_CHARS,
    VoiceError,
    check_audio_size,
    check_duration,
)
from app.voice.stt import get_stt_provider, transcribe_audio
from app.voice.text_for_speech import text_for_speech
from app.voice.tts import get_tts_provider, synthesize_speech

__all__ = [
    "VoiceError",
    "DEFAULT_LANGUAGE",
    "MAX_AUDIO_BYTES",
    "MAX_AUDIO_SECONDS",
    "MAX_TTS_CHARS",
    "check_audio_size",
    "check_duration",
    "transcribe_audio",
    "synthesize_speech",
    "get_stt_provider",
    "get_tts_provider",
    "text_for_speech",
]
