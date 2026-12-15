"""MIME helpers shared by the voice providers and the chat channels."""
from __future__ import annotations

WHATSAPP_AUDIO_MIME = "audio/ogg"
MP3_MIME = "audio/mpeg"


def normalize_mime(mime_type: str | None) -> str:
    """Collapse a MIME header to its base type.

    WhatsApp sends ``audio/ogg; codecs=opus`` (and gateways may forward
    ``audio/mpeg; codec=mp3``); providers and adapters compare base types.
    """
    value = (mime_type or "").strip().lower().split(";", 1)[0].strip()
    return value or WHATSAPP_AUDIO_MIME
