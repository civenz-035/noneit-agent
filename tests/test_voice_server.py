"""Server-side voice: STT/TTS providers, routes and channel voice notes."""
import asyncio
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from app.channels import ChannelAdapter, ChannelGateway, InboundMessage, OutboundMessage
from app.channels.baileys import BaileysAdapter
from app.channels.voice_notes import is_voice_note, voice_metadata
from app.channels.whatsapp import WhatsAppAdapter
from app.config import get_settings
from app.main import app
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse
from app.voice import VoiceError, synthesize_speech, text_for_speech, transcribe_audio
from app.voice import stt as stt_module
from app.voice.stt import TranscribeProvider, WhisperHTTPProvider, get_stt_provider
from app.voice.tts import EdgeTTSProvider


# ----------------------------------------------------------------- helpers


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


class _FakeCommunicate:
    """Stand-in for ``edge_tts.Communicate`` that records its arguments."""

    instances: List["_FakeCommunicate"] = []

    def __init__(self, text: str, voice: str, rate: str = "+0%") -> None:
        self.text = text
        self.voice = voice
        self.rate = rate
        _FakeCommunicate.instances.append(self)

    async def stream(self):
        yield {"type": "audio", "data": b"MP3-1"}
        yield {"type": "WordBoundary", "offset": 1}
        yield {"type": "audio", "data": b"MP3-2"}


def _fake_edge_tts(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("edge_tts")
    module.Communicate = _FakeCommunicate  # type: ignore[attr-defined]
    _FakeCommunicate.instances = []
    monkeypatch.setitem(sys.modules, "edge_tts", module)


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


# --------------------------------------------------------- text for speech


def test_text_for_speech_strips_markdown_links_and_emoji():
    raw = (
        "# หัวข้อ\n\n"
        "**ตัวหนา** และ `code` และ [ลิงก์](https://example.com/x) 🎉\n"
        "- ข้อแรก\n"
        "```python\nprint('อ่านไม่ออก')\n```\n"
        "ดู https://example.com/y ประกอบ"
    )
    spoken = text_for_speech(raw)
    assert "**" not in spoken and "`" not in spoken
    assert "https://" not in spoken
    assert "🎉" not in spoken
    assert "อ่านไม่ออก" not in spoken
    assert "หัวข้อ" in spoken and "ตัวหนา" in spoken and "ลิงก์" in spoken


def test_text_for_speech_keeps_thai_text_intact():
    assert text_for_speech("สวัสดีครับ วันนี้อากาศดี") == "สวัสดีครับ วันนี้อากาศดี"


# -------------------------------------------------------------------- TTS


def test_edge_tts_picks_voice_by_gender():
    provider = EdgeTTSProvider()
    assert provider.pick_voice("female") == "th-TH-PremwadeeNeural"
    assert provider.pick_voice("male") == "th-TH-NiwatNeural"
    assert EdgeTTSProvider(voice="th-TH-Custom").pick_voice("male") == "th-TH-Custom"


def test_synthesize_speech_streams_audio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)
    _fake_edge_tts(monkeypatch)
    audio, mime = asyncio.run(synthesize_speech("**สวัสดี** ครับ", "male"))
    assert audio == b"MP3-1MP3-2"
    assert mime == "audio/mpeg"
    assert _FakeCommunicate.instances[-1].voice == "th-TH-NiwatNeural"
    assert _FakeCommunicate.instances[-1].text == "สวัสดี ครับ"
    get_settings.cache_clear()


def test_synthesize_speech_reports_missing_package(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "edge_tts", None)
    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(synthesize_speech("สวัสดี", "female"))
    assert "edge-tts" in str(excinfo.value)
    assert excinfo.value.status_code == 503
    get_settings.cache_clear()


def test_voice_settings_rate_and_pitch_roundtrip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)
    client = TestClient(app)

    res = client.post("/api/settings/voice", json={"rate": 1.25, "pitch": 0.75})
    assert res.status_code == 200
    body = res.json()
    assert body["rate"] == 1.25
    assert body["pitch"] == 0.75

    bad = client.post("/api/settings/voice", json={"pitch": 0.2})
    assert bad.status_code == 400
    get_settings.cache_clear()


def test_synthesize_speech_falls_back_to_gtts_when_edge_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    _env(tmp_path, monkeypatch)

    class _FailingCommunicate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def stream(self):
            raise RuntimeError("WS 1006")
            yield {}

    monkeypatch.setitem(
        sys.modules, "edge_tts", types.SimpleNamespace(Communicate=_FailingCommunicate)
    )

    class _FakeGTTS:
        def __init__(self, text: str, lang: str = "th") -> None:
            self.text = text
            self.lang = lang

        def write_to_fp(self, buf: Any) -> None:
            buf.write(b"GTTS-MP3")

    monkeypatch.setitem(sys.modules, "gtts", types.SimpleNamespace(gTTS=_FakeGTTS))
    monkeypatch.setattr("app.voice.tts.EdgeTTSProvider.RETRY_BACKOFF_SEC", 0.0)

    audio, mime = asyncio.run(synthesize_speech("สวัสดีครับ", "female"))
    assert audio == b"GTTS-MP3"
    assert mime == "audio/mpeg"
    get_settings.cache_clear()


# -------------------------------------------------------------------- STT


def test_whisper_provider_posts_to_openai_compatible_endpoint(monkeypatch: pytest.MonkeyPatch):
    seen: Dict[str, Any] = {}
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, json={"text": " สวัสดีครับ "})

    def factory(*args: Any, **kwargs: Any):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    async def fake_wav(data: bytes, suffix: str = ".bin") -> bytes:
        return b"WAV-BYTES"

    monkeypatch.setattr("app.voice.stt.audio.to_wav_16k_mono", fake_wav)
    monkeypatch.setattr("app.voice.stt.httpx.AsyncClient", factory)

    provider = WhisperHTTPProvider(url="http://whisper.local/v1/audio/transcriptions")
    text = asyncio.run(provider.transcribe(b"OGG", "audio/ogg", "th"))
    assert text == "สวัสดีครับ"
    assert seen["url"].endswith("/v1/audio/transcriptions")
    assert b"WAV-BYTES" in seen["body"]


def test_whisper_provider_needs_a_url(monkeypatch: pytest.MonkeyPatch):
    async def fake_wav(data: bytes, suffix: str = ".bin") -> bytes:
        return b"WAV"

    monkeypatch.setattr("app.voice.stt.audio.to_wav_16k_mono", fake_wav)
    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(WhisperHTTPProvider(url="").transcribe(b"OGG", "audio/ogg", "th"))
    assert excinfo.value.status_code == 503


def test_whisper_provider_surfaces_http_errors(monkeypatch: pytest.MonkeyPatch):
    real_client = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any):
        kwargs["transport"] = httpx.MockTransport(
            lambda request: httpx.Response(500, text="boom")
        )
        return real_client(*args, **kwargs)

    async def fake_wav(data: bytes, suffix: str = ".bin") -> bytes:
        return b"WAV"

    monkeypatch.setattr("app.voice.stt.audio.to_wav_16k_mono", fake_wav)
    monkeypatch.setattr("app.voice.stt.httpx.AsyncClient", factory)
    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(
            WhisperHTTPProvider(url="http://whisper.local/x").transcribe(
                b"OGG", "audio/ogg", "th"
            )
        )
    assert excinfo.value.status_code == 502


def test_transcribe_provider_requires_a_bucket():
    provider = TranscribeProvider(bucket="")
    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(provider.transcribe(b"OGG", "audio/ogg", "th"))
    assert excinfo.value.status_code == 503
    assert "VOICE_TRANSCRIBE_BUCKET" in str(excinfo.value)


def test_transcribe_provider_uploads_polls_and_cleans_up(monkeypatch: pytest.MonkeyPatch):
    calls: Dict[str, Any] = {"put": [], "deleted": [], "jobs": []}

    class _S3:
        def put_object(self, **kwargs: Any) -> None:
            calls["put"].append(kwargs)

        def delete_object(self, **kwargs: Any) -> None:
            calls["deleted"].append(kwargs)

    class _Transcribe:
        def start_transcription_job(self, **kwargs: Any) -> None:
            calls["jobs"].append(kwargs)

        def get_transcription_job(self, **kwargs: Any) -> Dict[str, Any]:
            return {
                "TranscriptionJob": {
                    "TranscriptionJobStatus": "COMPLETED",
                    "Transcript": {"TranscriptFileUri": "https://s3.example/result.json"},
                }
            }

    fake_boto3 = types.SimpleNamespace(
        client=lambda name, region_name=None: _S3() if name == "s3" else _Transcribe()
    )

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> Dict[str, Any]:
            return {"results": {"transcripts": [{"transcript": " สวัสดี "}]}}

    monkeypatch.setattr(stt_module, "_boto3", lambda: fake_boto3)
    monkeypatch.setattr(stt_module.httpx, "get", lambda url, timeout=None: _Response())
    monkeypatch.setattr(TranscribeProvider, "POLL_INTERVAL_SEC", 0.0)

    provider = TranscribeProvider(bucket="par-voice", region="ap-southeast-1")
    text = asyncio.run(provider.transcribe(b"OGG", "audio/ogg", "th"))

    assert text == "สวัสดี"
    assert calls["put"][0]["Bucket"] == "par-voice"
    job = calls["jobs"][0]
    assert job["MediaFormat"] == "ogg"
    assert job["LanguageCode"] == "th-TH"
    assert job["Media"]["MediaFileUri"].startswith("s3://par-voice/voice/")
    assert calls["deleted"][0]["Key"].startswith("voice/")


def test_get_stt_provider_reads_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("VOICE_STT_PROVIDER", "whisper")
    monkeypatch.setenv("VOICE_STT_URL", "http://whisper.local/v1/audio/transcriptions")
    get_settings.cache_clear()
    assert isinstance(get_stt_provider(), WhisperHTTPProvider)
    get_settings.cache_clear()

    monkeypatch.setenv("VOICE_STT_PROVIDER", "transcribe")
    monkeypatch.setenv("VOICE_TRANSCRIBE_BUCKET", "par-voice")
    get_settings.cache_clear()
    assert isinstance(get_stt_provider(), TranscribeProvider)
    get_settings.cache_clear()


def test_transcribe_audio_rejects_empty_and_oversized_clips(monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(VoiceError):
        asyncio.run(transcribe_audio(b"", "audio/ogg"))
    with pytest.raises(VoiceError) as excinfo:
        asyncio.run(transcribe_audio(b"x" * (10 * 1024 * 1024 + 1), "audio/ogg"))
    assert excinfo.value.status_code == 413


# ------------------------------------------------------------------ routes


def test_tts_route_returns_audio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "app.api.routes.voice.synthesize_speech",
        lambda text, gender=None: _async_pair((b"MP3", "audio/mpeg")),
    )
    client = TestClient(app)
    response = client.post("/api/voice/tts", json={"text": "สวัสดี", "gender": "female"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == b"MP3"
    get_settings.cache_clear()


def test_tts_route_validates_gender(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)
    client = TestClient(app)
    response = client.post("/api/voice/tts", json={"text": "สวัสดี", "gender": "robot"})
    assert response.status_code == 400
    get_settings.cache_clear()


def test_stt_route_transcribes_upload(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)

    async def fake_transcribe(data: bytes, mime: str = "audio/ogg", language: str = "th") -> str:
        assert data == b"OGG-BYTES"
        assert mime == "audio/ogg"
        return "ข้อความจากเสียง"

    monkeypatch.setattr("app.api.routes.voice.transcribe_audio", fake_transcribe)
    client = TestClient(app)
    response = client.post(
        "/api/voice/stt",
        files={"file": ("note.ogg", b"OGG-BYTES", "audio/ogg")},
        data={"language": "th"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "ข้อความจากเสียง"
    get_settings.cache_clear()


def test_stt_route_maps_voice_errors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _env(tmp_path, monkeypatch)

    async def boom(data: bytes, mime: str = "audio/ogg", language: str = "th") -> str:
        raise VoiceError("ไม่ได้ยินเสียงพูดในคลิป", status_code=422)

    monkeypatch.setattr("app.api.routes.voice.transcribe_audio", boom)
    client = TestClient(app)
    response = client.post(
        "/api/voice/stt",
        files={"file": ("note.ogg", b"OGG", "audio/ogg")},
    )
    assert response.status_code == 422
    assert "ไม่ได้ยินเสียงพูด" in response.json()["detail"]
    get_settings.cache_clear()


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


def _async_pair(value):
    async def inner():
        return value

    return inner()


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
