"""QA regression tests for voice notes and reply modes."""
import asyncio
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest

from app.channels.baileys import BaileysAdapter
from app.channels.voice_notes import voice_metadata
from app.config import get_settings
from app.voice import transcribe_audio
from tests.test_voice_channel_notes import (
    _EchoProvider,
    _VoiceAdapter,
    _env,
    _voice_inbound,
)


# ------------------------------------------------- QA report regressions


def test_mime_parameters_are_stripped():
    """WhatsApp sends `audio/ogg; codecs=opus`; providers compare base types."""
    from app.channels.voice_notes import normalize_mime

    assert normalize_mime("audio/ogg; codecs=opus") == "audio/ogg"
    assert normalize_mime("AUDIO/MPEG ; codec=mp3") == "audio/mpeg"
    assert normalize_mime(None) == "audio/ogg"
    meta = voice_metadata(media_id="m", mime_type="audio/ogg; codecs=opus")
    assert meta["mime_type"] == "audio/ogg"


def test_transcribe_audio_uses_base_mime_for_provider(monkeypatch: pytest.MonkeyPatch):
    seen: Dict[str, Any] = {}

    class _Provider:
        async def transcribe(self, data: bytes, mime_type: str, language: str) -> str:
            seen["mime"] = mime_type
            return "ข้อความ"

    monkeypatch.setattr("app.voice.stt.get_stt_provider", lambda: _Provider())
    monkeypatch.setattr("app.voice.stt.audio.ffprobe_available", lambda: False)
    assert asyncio.run(transcribe_audio(b"OGG", "audio/ogg; codecs=opus", "th")) == "ข้อความ"
    assert seen["mime"] == "audio/ogg"


def test_voice_note_adapter_failure_falls_back_to_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """P0: an adapter/network error must not escape handle_message."""
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("VOICE_WHATSAPP_REPLY", "voice")
    get_settings.cache_clear()

    async def fake_transcribe(inbound: Any, adapter: Any = None) -> str:
        return "สวัสดีจากเสียง"

    async def fake_voice_audio(text: str):
        return b"OGG-REPLY", "audio/ogg"

    class _ExplodingAdapter(_VoiceAdapter):
        async def send_voice_note(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
            raise httpx.ConnectError("gateway unreachable")

    from app.channels import ChannelGateway

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", fake_transcribe)
    monkeypatch.setattr("app.channels.base.voice_reply_audio", fake_voice_audio)
    monkeypatch.setattr(
        "app.channels.base.BedrockMantleProvider", lambda *a, **kw: _EchoProvider()
    )
    adapter = _ExplodingAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["delivered"] is True
    assert len(adapter.texts) == 1
    get_settings.cache_clear()


def test_transcription_exception_replies_instead_of_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """P0: a downloader/provider exception (not just VoiceError) is reported."""
    _env(tmp_path, monkeypatch)

    async def boom(inbound: Any, adapter: Any = None) -> str:
        raise httpx.ConnectTimeout("media download timed out")

    from app.channels import ChannelGateway

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", boom)
    adapter = _VoiceAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["stop_reason"] == "voice_error"
    assert "ฟังข้อความเสียงไม่สำเร็จ" in result["reply"]
    assert len(adapter.texts) == 1
    get_settings.cache_clear()


def test_both_reply_mode_sends_voice_and_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("VOICE_WHATSAPP_REPLY", "both")
    get_settings.cache_clear()

    async def fake_transcribe(inbound: Any, adapter: Any = None) -> str:
        return "สวัสดีจากเสียง"

    async def fake_voice_audio(text: str):
        return b"OGG-REPLY", "audio/ogg"

    from app.channels import ChannelGateway

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", fake_transcribe)
    monkeypatch.setattr("app.channels.base.voice_reply_audio", fake_voice_audio)
    monkeypatch.setattr(
        "app.channels.base.BedrockMantleProvider", lambda *a, **kw: _EchoProvider()
    )
    adapter = _VoiceAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["delivered"] is True
    assert adapter.voices == [b"OGG-REPLY"]
    assert adapter.voice_mimes == ["audio/ogg"]
    assert len(adapter.texts) == 1
    get_settings.cache_clear()


def test_voice_reply_audio_keeps_real_mime_without_ffmpeg(monkeypatch: pytest.MonkeyPatch):
    """Without ffmpeg the MP3 goes out as MP3, not mislabelled as Ogg."""
    from app.channels.voice_notes import voice_reply_audio

    async def fake_synth(text: str):
        return b"MP3", "audio/mpeg"

    monkeypatch.setattr("app.channels.voice_notes.synthesize_speech", fake_synth)
    monkeypatch.setattr("app.channels.voice_notes.voice_audio.ffmpeg_available", lambda: False)

    audio, mime = asyncio.run(voice_reply_audio("สวัสดี"))
    assert audio == b"MP3"
    assert mime == "audio/mpeg"


def test_baileys_voice_note_uses_received_mime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _env(tmp_path, monkeypatch)
    seen: Dict[str, Any] = {}
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        return httpx.Response(200, json={"success": True, "message_id": "wa-1"})

    def factory(*args: Any, **kwargs: Any):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("app.channels.baileys.httpx.AsyncClient", factory)
    adapter = BaileysAdapter(gateway_url="http://gateway:3001")
    asyncio.run(adapter.send_voice_note("66812345678", b"MP3", None, "audio/mpeg"))

    assert b"audio/mpeg" in seen["body"]
    get_settings.cache_clear()
