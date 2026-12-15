"""Text-to-speech providers.

``edge`` (edge-tts) is the only provider today: free, no API key, and it has
Thai neural voices for both genders. The web UI keeps using the browser voice
unless ``VOICE_WEB_ENGINE=server``.
"""
from __future__ import annotations

import asyncio
import io
from abc import ABC, abstractmethod
from typing import Dict, Optional, Tuple

from app.config import get_settings
from app.voice import audio
from app.voice.limits import MAX_TTS_CHARS, TTS_TIMEOUT_SEC, VoiceError
from app.voice.text_for_speech import text_for_speech

MP3_MIME = "audio/mpeg"


def parse_tts_scale(raw: Optional[str], lo: float = 0.5, hi: float = 2.0) -> float:
    """Convert '+20%' / '-15%' / '0.85' into a clamped multiplier (1.0 = normal)."""
    text = (raw or "").strip()
    if not text:
        return 1.0
    try:
        if text.endswith("%"):
            val = 1.0 + float(text[:-1]) / 100.0
        else:
            val = float(text)
    except ValueError:
        return 1.0
    return max(lo, min(hi, round(val, 2)))


def format_tts_pct(scale: float, lo: float = 0.5, hi: float = 2.0) -> str:
    """Convert a multiplier (e.g. 0.85) into a signed percentage string ('-15%')."""
    clamped = max(lo, min(hi, scale))
    return f"{round((clamped - 1.0) * 100):+d}%"


class TTSProvider(ABC):
    """One way of turning text into spoken audio."""

    name = "base"

    @abstractmethod
    async def synthesize(self, text: str, gender: str) -> Tuple[bytes, str]:
        """Return ``(audio_bytes, mime_type)``; raise :class:`VoiceError`."""


class EdgeTTSProvider(TTSProvider):
    """edge-tts (Microsoft Edge read-aloud voices)."""

    name = "edge"
    VOICES: Dict[str, str] = {
        "female": "th-TH-PremwadeeNeural",
        "male": "th-TH-NiwatNeural",
    }

    RETRY_BACKOFF_SEC = 1.5

    def __init__(
        self,
        voice: str = "",
        rate: str = "+0%",
        timeout: float = TTS_TIMEOUT_SEC,
        attempts: int = 3,
    ) -> None:
        self.voice = (voice or "").strip()
        self.rate = rate or "+0%"
        self.timeout = timeout
        self.attempts = max(1, attempts)

    def pick_voice(self, gender: str) -> str:
        if self.voice:
            return self.voice
        return self.VOICES.get((gender or "female").strip().lower(), self.VOICES["female"])

    async def synthesize(self, text: str, gender: str) -> Tuple[bytes, str]:
        edge_tts = _edge_tts()
        voice = self.pick_voice(gender)
        last_error: Exception = VoiceError("ไม่ได้เสียงจาก edge-tts", status_code=502)
        for attempt in range(self.attempts):
            if attempt:
                await asyncio.sleep(self.RETRY_BACKOFF_SEC * attempt)
            try:
                communicate = edge_tts.Communicate(text, voice, rate=self.rate)
            except Exception as exc:
                raise VoiceError(f"เตรียมเสียงพูดไม่สำเร็จ: {exc}", status_code=502)

            chunks = bytearray()

            async def collect() -> None:
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio" and chunk.get("data"):
                        chunks.extend(chunk["data"])

            try:
                await asyncio.wait_for(collect(), self.timeout)
            except asyncio.TimeoutError:
                raise VoiceError("สร้างเสียงพูดนานเกินกำหนด", status_code=504)
            except VoiceError:
                raise
            except Exception as exc:
                if attempt == self.attempts - 1:
                    raise VoiceError(f"สร้างเสียงพูดไม่สำเร็จ: {exc}", status_code=502)
                last_error = exc
                continue
            if chunks:
                return bytes(chunks), MP3_MIME
        raise VoiceError(f"สร้างเสียงพูดไม่สำเร็จ: {last_error}", status_code=502)


def _edge_tts():
    try:
        import edge_tts  # lazy: the app and its tests run without the package
    except ImportError as exc:
        raise VoiceError(
            "ต้องติดตั้ง edge-tts ก่อนใช้เสียงพูดจากเซิร์ฟเวอร์ (pip install edge-tts)",
            status_code=503,
        ) from exc
    return edge_tts


def _gtts():
    try:
        from gtts import gTTS  # lazy: tests and minimal installs run without it
    except ImportError as exc:
        raise VoiceError(
            "ต้องติดตั้ง gTTS ก่อนใช้เสียงพูดสำรอง (pip install gTTS)",
            status_code=503,
        ) from exc
    return gTTS


class GTTSProvider(TTSProvider):
    """Google Translate TTS (HTTP fallback when edge-tts is blocked)."""

    name = "gtts"

    def __init__(self, lang: str = "th", timeout: float = TTS_TIMEOUT_SEC) -> None:
        self.lang = (lang or "th").split("-", 1)[0].strip().lower() or "th"
        self.timeout = timeout

    async def synthesize(self, text: str, gender: str) -> Tuple[bytes, str]:
        gTTS = _gtts()

        def _render() -> bytes:
            buf = io.BytesIO()
            gTTS(text=text, lang=self.lang).write_to_fp(buf)
            return buf.getvalue()

        try:
            audio = await asyncio.wait_for(asyncio.to_thread(_render), self.timeout)
        except asyncio.TimeoutError:
            raise VoiceError("สร้างเสียงพูดสำรองนานเกินกำหนด", status_code=504)
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError(f"สร้างเสียงพูดสำรองไม่สำเร็จ: {exc}", status_code=502)
        if not audio:
            raise VoiceError("ไม่ได้เสียงจาก gTTS", status_code=502)
        return audio, MP3_MIME


def get_tts_provider(name: Optional[str] = None) -> TTSProvider:
    settings = get_settings()
    choice = (name or settings.voice_tts_provider or "edge").strip().lower()
    if choice == "edge":
        return EdgeTTSProvider(
            voice=settings.voice_tts_voice,
            rate=settings.voice_tts_rate,
        )
    if choice == "gtts":
        return GTTSProvider(lang=settings.voice_stt_language)
    raise VoiceError(f"ไม่รู้จัก VOICE_TTS_PROVIDER '{choice}'", status_code=500)


async def synthesize_speech(
    text: str,
    gender: Optional[str] = None,
    rate: Optional[float] = None,
    pitch: Optional[float] = None,
) -> Tuple[bytes, str]:
    """Readable text in, spoken audio out."""
    clean = text_for_speech(text)
    if not clean:
        raise VoiceError("ไม่มีข้อความให้อ่านออกเสียง")
    if len(clean) > MAX_TTS_CHARS:
        raise VoiceError(
            f"ข้อความยาวเกิน {MAX_TTS_CHARS} ตัวอักษร — ส่งเป็นท่อน ๆ",
            status_code=413,
        )
    settings = get_settings()
    chosen = (gender or settings.voice_gender or "female").strip().lower()
    rate_scale = rate if rate is not None else parse_tts_scale(settings.voice_tts_rate, 0.5, 2.0)
    pitch_scale = pitch if pitch is not None else parse_tts_scale(settings.voice_tts_pitch, 0.5, 1.6)
    provider = get_tts_provider()
    if isinstance(provider, EdgeTTSProvider) and rate is not None:
        provider.rate = format_tts_pct(rate_scale, 0.5, 2.0)

    try:
        raw, mime = await provider.synthesize(clean, chosen)
        used_provider = provider.name
    except VoiceError as exc:
        # Cloud/datacenter IPs are sometimes blocked by edge-tts (WS 1006);
        # fall back to HTTP gTTS when available instead of failing with 502.
        if provider.name == "edge" and exc.status_code in (502, 504):
            try:
                raw, mime = await GTTSProvider(lang=settings.voice_stt_language).synthesize(
                    clean, chosen
                )
                used_provider = "gtts"
            except VoiceError:
                raise exc
        else:
            raise

    # Apply ffmpeg pitch (and speed for gTTS) when non-default and ffmpeg is available.
    needs_rate = used_provider != "edge" and abs(rate_scale - 1.0) >= 0.02
    needs_pitch = abs(pitch_scale - 1.0) >= 0.02
    if (needs_rate or needs_pitch) and audio.ffmpeg_available():
        effective_rate = rate_scale if used_provider != "edge" else 1.0
        try:
            raw = await audio.adjust_mp3_speed_pitch(
                raw, rate=effective_rate, pitch=pitch_scale
            )
        except VoiceError:
            pass
    return raw, mime
