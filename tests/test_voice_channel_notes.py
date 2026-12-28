"""Voice note channel, gateway and reply-mode tests."""
import asyncio
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytest

from app.channels import ChannelAdapter, ChannelGateway, InboundMessage, OutboundMessage
from app.channels.baileys import BaileysAdapter
from app.channels.voice_notes import is_voice_note, voice_metadata
from app.channels.whatsapp import WhatsAppAdapter
from app.config import get_settings
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse
from app.voice import VoiceError, transcribe_audio
from app.voice.tts import EdgeTTSProvider


def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    monkeypatch.setenv("CHANNEL_POLICIES_PATH", str(tmp_path / "policies.yaml"))
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.delenv("VOICE_STT_PROVIDER", raising=False)
    monkeypatch.delenv("VOICE_WHATSAPP_REPLY", raising=False)
    monkeypatch.delenv("VOICE_WEB_ENGINE", raising=False)
    get_settings.cache_clear()


class _EchoProvider(BaseProvider):
    async def __aenter__(self) -> "_EchoProvider":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def complete(
        self,
        messages: List[ProviderMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> ProviderResponse:
        return ProviderResponse(
            message=ProviderMessage(role="assistant", content="ได้ยินแล้ว"),
            model=model or "test-model",
            finish_reason="stop",
        )


class _VoiceAdapter(ChannelAdapter):
    """Adapter that records text replies and voice notes."""

    channel_name = "baileys"

    def __init__(self) -> None:
        self.texts: List[OutboundMessage] = []
        self.voices: List[bytes] = []
        self.voice_mimes: List[str] = []

    def parse_webhook(self, payload: Dict[str, Any]) -> List[InboundMessage]:
        return []

    async def send_message(self, message: OutboundMessage) -> Dict[str, Any]:
        self.texts.append(message)
        return {"ok": True}

    async def send_voice_note(
        self,
        chat_id: str,
        audio: bytes,
        reply_to_message_id: Optional[str] = None,
        mime_type: str = "audio/ogg",
    ) -> Dict[str, Any]:
        self.voices.append(audio)
        self.voice_mimes.append(mime_type)
        return {"success": True, "message_id": "wa-1"}


# ------------------------------------------------------------- channel side


def test_cloud_api_webhook_marks_voice_notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _env(tmp_path, monkeypatch)
    adapter = WhatsAppAdapter(
        verify_token="verify",
        access_token="token",
        phone_number_id="123",
        app_secret="secret",
    )
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "123"},
                            "contacts": [{"wa_id": "66812345678", "profile": {"name": "A"}}],
                            "messages": [
                                {
                                    "id": "wamid.1",
                                    "from": "66812345678",
                                    "timestamp": "1",
                                    "type": "audio",
                                    "audio": {"id": "media-1", "mime_type": "audio/ogg"},
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }
    inbound = adapter.parse_webhook(payload)
    assert len(inbound) == 1
    assert is_voice_note(inbound[0])
    assert inbound[0].metadata["voice_note"]["media_id"] == "media-1"
    assert inbound[0].text == ""
    get_settings.cache_clear()


def test_cloud_api_sends_voice_note_in_two_steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _env(tmp_path, monkeypatch)
    requests: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-42"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})

    adapter = WhatsAppAdapter(
        verify_token="verify",
        access_token="token",
        phone_number_id="123",
        app_secret="secret",
        http_transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(adapter.send_voice_note("66812345678", b"OGG", "wamid.in"))

    assert result["sent"] == 1
    assert len(requests) == 2
    assert requests[0].url.path.endswith("/123/media")
    assert b"OGG" in requests[0].content
    assert b"media-42" in requests[1].content
    get_settings.cache_clear()


def test_baileys_adapter_accepts_inline_audio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _env(tmp_path, monkeypatch)
    adapter = BaileysAdapter(gateway_url="http://localhost:3001")
    inbound = adapter.parse_webhook(
        {
            "id": "ABC",
            "from": "66812345678",
            "text": "[Voice Message]",
            "type": "audio",
            "audioBase64": "T0dH",
            "audioMimeType": "audio/ogg",
        }
    )
    parsed = inbound[0]
    assert is_voice_note(parsed)
    assert parsed.metadata["voice_note"]["audio_base64"] == "T0dH"
    assert parsed.text == ""
    get_settings.cache_clear()


def test_baileys_adapter_posts_voice_note_to_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)
    seen: Dict[str, Any] = {}
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, json={"success": True, "message_id": "wa-9"})

    def factory(*args: Any, **kwargs: Any):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("app.channels.baileys.httpx.AsyncClient", factory)
    adapter = BaileysAdapter(gateway_url="http://gateway:3001", gateway_token="t")
    result = asyncio.run(adapter.send_voice_note("66812345678", b"OGG", "ABC"))

    assert result["success"] is True
    assert seen["url"].endswith("/send-audio")
    assert b"T0dH" in seen["body"]  # base64 of b"OGG"
    get_settings.cache_clear()


# ------------------------------------------------------------- gateway flow


def _voice_inbound() -> InboundMessage:
    return InboundMessage(
        channel="baileys",
        sender_id="66812345678",
        chat_id="66812345678",
        text="",
        message_id="ABC",
        metadata={"voice_note": voice_metadata(audio_base64="T0dH", mime_type="audio/ogg")},
    )


def test_voice_note_is_transcribed_before_the_agent_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)

    async def fake_transcribe(inbound: Any, adapter: Any = None) -> str:
        return "สวัสดีจากเสียง"

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", fake_transcribe)
    monkeypatch.setattr(
        "app.channels.base.BedrockMantleProvider", lambda *a, **kw: _EchoProvider()
    )
    adapter = _VoiceAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["reply"] == "ได้ยินแล้ว"
    assert result["delivered"] is True
    assert adapter.texts, "text reply expected when VOICE_WHATSAPP_REPLY=text"
    assert adapter.voices == []
    get_settings.cache_clear()


def test_voice_note_failure_replies_with_text_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)

    async def boom(inbound: Any, adapter: Any = None) -> str:
        raise VoiceError("ดาวน์โหลดข้อความเสียงไม่สำเร็จ")

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", boom)
    adapter = _VoiceAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["stop_reason"] == "voice_error"
    assert "ฟังข้อความเสียงไม่สำเร็จ" in result["reply"]
    assert result["delivered"] is True
    assert len(adapter.texts) == 1
    get_settings.cache_clear()


def test_voice_reply_mode_answers_with_a_voice_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("VOICE_WHATSAPP_REPLY", "voice")
    get_settings.cache_clear()

    async def fake_transcribe(inbound: Any, adapter: Any = None) -> str:
        return "สวัสดีจากเสียง"

    async def fake_voice_audio(text: str):
        assert text == "ได้ยินแล้ว"
        return b"OGG-REPLY", "audio/ogg"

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
    assert adapter.texts == []
    get_settings.cache_clear()


def test_voice_reply_falls_back_to_text_when_tts_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("VOICE_WHATSAPP_REPLY", "voice")
    get_settings.cache_clear()

    async def fake_transcribe(inbound: Any, adapter: Any = None) -> str:
        return "สวัสดีจากเสียง"

    async def broken_voice_audio(text: str):
        raise VoiceError("สร้างเสียงพูดไม่สำเร็จ")

    monkeypatch.setattr("app.channels.base.transcribe_inbound_voice", fake_transcribe)
    monkeypatch.setattr("app.channels.base.voice_reply_audio", broken_voice_audio)
    monkeypatch.setattr(
        "app.channels.base.BedrockMantleProvider", lambda *a, **kw: _EchoProvider()
    )
    adapter = _VoiceAdapter()
    gateway = ChannelGateway(adapter=adapter)

    result = asyncio.run(gateway.handle_message(_voice_inbound()))

    assert result["delivered"] is True
    assert adapter.voices == []
    assert len(adapter.texts) == 1
    get_settings.cache_clear()


def test_edge_tts_retries_transient_failures(monkeypatch: pytest.MonkeyPatch):
    """P2: a mid-stream drop is retried with backoff before giving up."""
    calls = {"count": 0}

    class _FlakyCommunicate:
        def __init__(self, text: str, voice: str, rate: str = "+0%") -> None:
            pass

        async def stream(self):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ConnectionError("socket dropped")
            yield {"type": "audio", "data": b"MP3"}

    module = types.ModuleType("edge_tts")
    module.Communicate = _FlakyCommunicate  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "edge_tts", module)
    monkeypatch.setattr(EdgeTTSProvider, "RETRY_BACKOFF_SEC", 0.0)

    audio, mime = asyncio.run(EdgeTTSProvider().synthesize("สวัสดี", "female"))
    assert audio == b"MP3" and mime == "audio/mpeg"
    assert calls["count"] == 2


def test_edge_tts_gives_up_after_attempts(monkeypatch: pytest.MonkeyPatch):
    calls = {"count": 0}

    class _DeadCommunicate:
        def __init__(self, text: str, voice: str, rate: str = "+0%") -> None:
            pass

        async def stream(self):
            calls["count"] += 1
            raise ConnectionError("still down")
            yield  # pragma: no cover - keeps this an async generator

    module = types.ModuleType("edge_tts")
    module.Communicate = _DeadCommunicate  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "edge_tts", module)
    monkeypatch.setattr(EdgeTTSProvider, "RETRY_BACKOFF_SEC", 0.0)

    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(EdgeTTSProvider(attempts=3).synthesize("สวัสดี", "female"))
    assert excinfo.value.status_code == 502
    assert calls["count"] == 3



