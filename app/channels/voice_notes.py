"""Inbound and outbound voice notes shared by the chat channels.

A channel adapter downloads the clip (or the gateway hands it over base64) and
this module turns it into text through :mod:`app.voice`; replies can go back as
a spoken voice note in the same file format WhatsApp renders as one.
"""
from __future__ import annotations

import base64
from typing import Any, Dict, Optional, Tuple

from app.voice import VoiceError, synthesize_speech, transcribe_audio
from app.voice import audio as voice_audio
from app.voice.mime import MP3_MIME, WHATSAPP_AUDIO_MIME, normalize_mime

VOICE_NOTE_KEY = "voice_note"


def voice_metadata(
    media_id: Optional[str] = None,
    mime_type: Optional[str] = None,
    audio_base64: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the ``metadata["voice_note"]`` block adapters attach."""
    meta: Dict[str, Any] = {"mime_type": normalize_mime(mime_type)}
    if media_id:
        meta["media_id"] = media_id
    if audio_base64:
        meta["audio_base64"] = audio_base64
    return meta


def is_voice_note(inbound: Any) -> bool:
    metadata = getattr(inbound, "metadata", None) or {}
    return bool(metadata.get(VOICE_NOTE_KEY))


def _voice_meta(inbound: Any) -> Dict[str, Any]:
    metadata = getattr(inbound, "metadata", None) or {}
    return metadata.get(VOICE_NOTE_KEY) or {}


async def inbound_voice_bytes(inbound: Any, adapter: Any = None) -> bytes:
    """Bytes of an inbound voice note: inline base64 first, then a download."""
    meta = _voice_meta(inbound)
    encoded = meta.get("audio_base64")
    if encoded:
        try:
            return base64.b64decode(encoded)
        except Exception as exc:
            raise VoiceError("ข้อมูลเสียงจาก gateway เสียหาย") from exc
    media_id = meta.get("media_id")
    if media_id and adapter is not None:
        data = await adapter.fetch_voice_note(str(media_id))
        if data:
            return data
    raise VoiceError("ดาวน์โหลดข้อความเสียงไม่สำเร็จ")


async def transcribe_inbound_voice(inbound: Any, adapter: Any = None) -> str:
    """Download (if needed) and transcribe an inbound voice note."""
    data = await inbound_voice_bytes(inbound, adapter)
    return await transcribe_audio(data, normalize_mime(_voice_meta(inbound).get("mime_type")))


async def voice_reply_audio(text: str) -> Tuple[bytes, str]:
    """Spoken reply in the format WhatsApp shows as a voice note.

    Without ffmpeg the MP3 from edge-tts goes out as-is and the mime tells the
    adapter what it is sending; with ffmpeg we always deliver Ogg/Opus.
    """
    spoken, mp3_mime = await synthesize_speech(text)
    if voice_audio.ffmpeg_available():
        try:
            return await voice_audio.to_ogg_opus(spoken), WHATSAPP_AUDIO_MIME
        except VoiceError:
            pass
    return spoken, normalize_mime(mp3_mime) or MP3_MIME