"""Shared limits and the error type every voice provider raises.

Callers (HTTP routes, channel adapters) turn :class:`VoiceError` into a short
reply for the user; nothing in the voice path is allowed to crash a channel.
"""
from __future__ import annotations

from typing import Optional

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 120.0
MAX_TTS_CHARS = 4000
STT_TIMEOUT_SEC = 90.0
TTS_TIMEOUT_SEC = 60.0
DEFAULT_LANGUAGE = "th"


class VoiceError(RuntimeError):
    """A voice request failed in a way the caller should report."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def check_audio_size(size: int) -> None:
    """Reject an empty or oversized clip before it reaches a provider."""
    if not size:
        raise VoiceError("ไฟล์เสียงว่างเปล่า")
    if size > MAX_AUDIO_BYTES:
        megabytes = MAX_AUDIO_BYTES // (1024 * 1024)
        raise VoiceError(f"ไฟล์เสียงใหญ่เกิน {megabytes} MB", status_code=413)


def check_duration(seconds: Optional[float]) -> None:
    """Reject a clip longer than the transcription budget."""
    if seconds and seconds > MAX_AUDIO_SECONDS:
        raise VoiceError(
            f"คลิปเสียงยาวเกิน {int(MAX_AUDIO_SECONDS)} วินาที",
            status_code=413,
        )
