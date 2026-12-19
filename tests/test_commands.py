"""Tests for slash command registry and ChannelGateway integration."""
import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from app.channels import ChannelAdapter, ChannelGateway, InboundMessage, OutboundMessage
from app.commands import CommandRegistry
from app.config import get_settings
from app.memory import SQLiteSessionStore
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse, ToolCall
from app.security import PendingApproval, SQLiteApprovalStore


def _setup_temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("SESSIONS_DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    get_settings.cache_clear()


def test_command_parse_ignores_paths_and_plain_text():
    assert CommandRegistry.parse("hello world") is None
    assert CommandRegistry.parse("/") is None
    assert CommandRegistry.parse("/home/ubuntu/file.txt") is None
    assert CommandRegistry.parse("/help") == ("help", "")
    assert CommandRegistry.parse("  /git-update   fix auth  ") == (
        "git-update",
        "fix auth",
    )


def test_command_defaults_help_status_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_temp_env(tmp_path, monkeypatch)
    registry = CommandRegistry()
    created = registry.ensure_defaults()
    assert "git-update.md" in created
    assert "handoffs.md" in created

    session_id = "baileys:66812345678"
    SQLiteSessionStore().append_messages(
        session_id, [{"role": "user", "content": "hi"}]
    )

    help_res = asyncio.run(registry.dispatch("/help", session_id=session_id))
    assert help_res is not None and help_res.handled is True
    assert "/git-update" in (help_res.reply_text or "")
    assert "/handoffs" in (help_res.reply_text or "")
    assert "/approve" in (help_res.reply_text or "")

    status_res = asyncio.run(registry.dispatch("/status", session_id=session_id))
    assert status_res is not None and status_res.handled is True
    assert "Messages in history: 1" in (status_res.reply_text or "")

    clear_res = asyncio.run(registry.dispatch("/clear", session_id=session_id))
    assert clear_res is not None and clear_res.handled is True
    assert SQLiteSessionStore().get_history(session_id) == []
    get_settings.cache_clear()


def test_prompt_command_expansion_with_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_temp_env(tmp_path, monkeypatch)
    registry = CommandRegistry()
    registry.ensure_defaults()

    res = asyncio.run(
        registry.dispatch("/git-update feat: add commands", session_id="s1")
    )
    assert res is not None
    assert res.handled is False
    assert res.expanded_prompt is not None
    assert "feat: add commands" in res.expanded_prompt
    assert "git add -A" in res.expanded_prompt
    get_settings.cache_clear()


def test_reject_and_approve_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_temp_env(tmp_path, monkeypatch)
    session_id = "baileys:66812345678"
    store = SQLiteApprovalStore()
    store.save(
        PendingApproval(
            run_id="baileys_abc123",
            session_id=session_id,
            system_prompt="sys",
            model="test-model",
            max_steps=3,
            current_step=1,
            history_offset=0,
            messages=[{"role": "user", "content": "check time"}],
            pending_tool_calls=[
                ToolCall(id="tc_1", name="get_current_time", arguments={})
            ],
            steps=[],
        )
    )

    registry = CommandRegistry()
    rej = asyncio.run(registry.dispatch("/reject", session_id=session_id))
    assert rej is not None and rej.handled is True
    assert "Rejected" in (rej.reply_text or "")
    assert store.get("baileys_abc123") is None

    # Now test /approve resuming AgentLoop
    store.save(
        PendingApproval(
            run_id="baileys_def456",
            session_id=session_id,
            system_prompt="sys",
            model="test-model",
            max_steps=3,
            current_step=1,
            history_offset=0,
            messages=[{"role": "user", "content": "check time"}],
            pending_tool_calls=[
                ToolCall(id="tc_2", name="get_current_time", arguments={})
            ],
            steps=[],
        )
    )

    class _DummyProvider(BaseProvider):
        async def __aenter__(self) -> "_DummyProvider":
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
                message=ProviderMessage(
                    role="assistant",
                    content="Approved and completed!",
                ),
                model=model or "test-model",
                finish_reason="stop",
            )

    monkeypatch.setattr(
        "app.commands.approvals.BedrockMantleProvider",
        lambda *a, **kw: _DummyProvider(),
    )

    app_res = asyncio.run(registry.dispatch("/approve", session_id=session_id))
    assert app_res is not None and app_res.handled is True
    assert app_res.reply_text == "Approved and completed!"
    assert store.get("baileys_def456") is None
    get_settings.cache_clear()


class _FakeAdapter(ChannelAdapter):
    channel_name = "baileys"

    def __init__(self) -> None:
        self.sent: List[OutboundMessage] = []

    def parse_webhook(self, payload: Dict[str, Any]) -> List[InboundMessage]:
        return []

    async def send_message(self, message: OutboundMessage) -> Dict[str, Any]:
        self.sent.append(message)
        return {"success": True}


def test_channel_gateway_uses_commands_and_persona(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_temp_env(tmp_path, monkeypatch)
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "SOUL.md").write_text("Always be Cupid.", encoding="utf-8")

    captured_prompts: List[str] = []

    class _CaptureProvider(BaseProvider):
        async def __aenter__(self) -> "_CaptureProvider":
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
            captured_prompts.append(str(messages[0]["content"]))
            return ProviderResponse(
                message=ProviderMessage(
                    role="assistant",
                    content="Done!",
                ),
                model=model or "test-model",
                finish_reason="stop",
            )

    monkeypatch.setattr(
        "app.channels.base.BedrockMantleProvider",
        lambda *a, **kw: _CaptureProvider(),
    )

    adapter = _FakeAdapter()
    gateway = ChannelGateway(adapter=adapter)

    # 1. /help handled directly without provider
    res_help = asyncio.run(
        gateway.handle_message(
            InboundMessage(
                channel="baileys",
                sender_id="66812345678",
                chat_id="66812345678",
                text="/help",
            )
        )
    )
    assert res_help["stop_reason"] == "command"
    assert len(captured_prompts) == 0

    # 2. /handoffs expands template and includes SOUL.md in system prompt
    res_handoff = asyncio.run(
        gateway.handle_message(
            InboundMessage(
                channel="baileys",
                sender_id="66812345678",
                chat_id="66812345678",
                text="/handoffs",
            )
        )
    )
    assert res_handoff["reply"] == "Done!"
    assert len(captured_prompts) == 1
    assert "Always be Cupid." in captured_prompts[0]
    get_settings.cache_clear()


def test_web_commands_endpoint_and_agent_run_slash_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from fastapi.testclient import TestClient
    from app.main import app

    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    get_settings.cache_clear()

    client = TestClient(app)
    list_resp = client.get("/api/commands")
    assert list_resp.status_code == 200
    payload = list_resp.json()
    assert any(c["name"] == "help" for c in payload["builtin"])
    assert any(c["name"] == "git-update" for c in payload["workflows"])

    # /help via /api/agent/run executes without calling provider
    run_resp = client.post(
        "/api/agent/run",
        json={"prompt": "/help", "session_id": "web_test_1"},
    )
    assert run_resp.status_code == 200
    body = run_resp.json()
    assert body["stop_reason"] == "command"
    assert "/git-update" in body["answer"]
    get_settings.cache_clear()


def test_baileys_webhook_token_and_status_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from fastapi.testclient import TestClient
    import httpx
    from app.main import app

    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.setenv("BAILEYS_GATEWAY_URL", "http://localhost:3001")
    monkeypatch.setenv("BAILEYS_GATEWAY_TOKEN", "secret-gw-token")
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    get_settings.cache_clear()

    client = TestClient(app)

    # Rejects missing/invalid bearer token
    bad = client.post("/api/channels/baileys/webhook", json={"id": "m1"})
    assert bad.status_code == 401

    # Accepts valid bearer token (empty messages list -> 0 processed)
    ok = client.post(
        "/api/channels/baileys/webhook",
        json={"messages": []},
        headers={"Authorization": "Bearer secret-gw-token"},
    )
    assert ok.status_code == 200
    assert ok.json()["processed"] == 0

    # /api/channels/baileys/status forwards token and returns status
    class _MockAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_MockAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> httpx.Response:
            assert headers and headers.get("Authorization") == "Bearer secret-gw-token"
            return httpx.Response(
                200,
                json={"connected": True, "phoneNumber": "66918758443"},
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr("app.api.routes.channels_baileys.httpx.AsyncClient", _MockAsyncClient)
    status_resp = client.get("/api/channels/baileys/status")
    assert status_resp.status_code == 200
    sdata = status_resp.json()
    assert sdata["online"] is True
    assert sdata["connected"] is True
    assert sdata["phoneNumber"] == "66918758443"
    get_settings.cache_clear()


def test_help_categories_and_command_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_temp_env(tmp_path, monkeypatch)
    reg = CommandRegistry()
    reg.ensure_defaults()

    overview = asyncio.run(reg.dispatch("/help", session_id="s1"))
    assert overview is not None and "/help policy" in (overview.reply_text or "")

    policy_help = asyncio.run(reg.dispatch("/help policy", session_id="s1"))
    assert policy_help is not None and "/policy dm" in (policy_help.reply_text or "")

    setting_help = asyncio.run(reg.dispatch("/help setting", session_id="s1"))
    assert setting_help is not None and "SOUL.md" in (setting_help.reply_text or "")

    wf_help = asyncio.run(reg.dispatch("/help workflow", session_id="s1"))
    assert wf_help is not None and "/git-update" in (wf_help.reply_text or "")

    cmd_help = asyncio.run(reg.dispatch("/help git-update", session_id="s1"))
    assert cmd_help is not None and "/git-update" in (cmd_help.reply_text or "")
    get_settings.cache_clear()


def test_model_and_reset_commands_and_web_status_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from fastapi.testclient import TestClient
    from app.main import app

    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    monkeypatch.delenv("PAR_READONLY_TOKEN", raising=False)
    get_settings.cache_clear()

    reg = CommandRegistry()
    session_id = "web_model_test"
    SQLiteSessionStore().append_messages(
        session_id, [{"role": "user", "content": "hello"}]
    )

    # /model switches per-session model and /status reflects it
    m_set = asyncio.run(reg.dispatch("/model claude-3-7-sonnet", session_id=session_id))
    assert m_set is not None and "claude-3-7-sonnet" in (m_set.reply_text or "")

    st = asyncio.run(reg.dispatch("/status", session_id=session_id))
    assert st is not None and "claude-3-7-sonnet" in (st.reply_text or "")

    # Web UI /api/agent/run passes request.model to /status
    client = TestClient(app)
    resp = client.post(
        "/api/agent/run",
        json={"prompt": "/status", "session_id": session_id, "model": "ui-picked-model"},
    )
    assert resp.status_code == 200
    assert "ui-picked-model" in resp.json()["answer"]

    # /reset clears both history and model override
    rst = asyncio.run(reg.dispatch("/reset", session_id=session_id))
    assert rst is not None and "cleared" in (rst.reply_text or "").lower()
    assert SQLiteSessionStore().get_history(session_id) == []
    assert SQLiteSessionStore().get_session_model(session_id) is None
    get_settings.cache_clear()


def test_thinking_command_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.commands.settings import resolve_thinking_level

    _setup_temp_env(tmp_path, monkeypatch)
    session_id = "web:test-thinking"
    registry = CommandRegistry()

    shown = asyncio.run(registry.dispatch("/thinking", session_id=session_id))
    assert shown is not None and shown.handled is True
    assert "Thinking: `off`" in (shown.reply_text or "")

    set_res = asyncio.run(registry.dispatch("/thinking high", session_id=session_id))
    assert "high" in (set_res.reply_text or "")
    assert resolve_thinking_level(session_id) == "high"

    asyncio.run(registry.dispatch("/thinking medium", session_id=session_id))
    assert resolve_thinking_level(session_id) == "medium"

    bad = asyncio.run(registry.dispatch("/thinking banana", session_id=session_id))
    assert "off, low, medium" in (bad.reply_text or "")
    assert resolve_thinking_level(session_id) == "medium"

    asyncio.run(registry.dispatch("/thinking default", session_id=session_id))
    assert resolve_thinking_level(session_id) == "off"


def test_thinking_falls_back_to_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.commands.settings import resolve_thinking_level

    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.setenv("THINKING_MODE", "medium")
    get_settings.cache_clear()
    assert resolve_thinking_level("web:no-override") == "medium"


def test_settings_and_set_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json as _json
    import os

    from app.settings_store import load_overrides

    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    get_settings.cache_clear()
    registry = CommandRegistry()
    session_id = "web:test-settings"

    listing = asyncio.run(registry.dispatch("/settings", session_id=session_id))
    assert listing is not None and listing.handled is True
    text = listing.reply_text or ""
    assert "MODEL_NAME" in text and "THINKING_MODE" in text

    filtered = asyncio.run(registry.dispatch("/settings web", session_id=session_id))
    filtered_text = filtered.reply_text or ""
    assert "WEB_SEARCH_PROVIDER" in filtered_text
    assert "MEMORY_DB_PATH" not in filtered_text

    set_res = asyncio.run(
        registry.dispatch("/set MODEL_NAME test-model-1", session_id=session_id)
    )
    assert "MODEL_NAME" in (set_res.reply_text or "")
    assert get_settings().model_name == "test-model-1"

    missing = asyncio.run(registry.dispatch("/set MODEL_NAME", session_id=session_id))
    assert "ใช้" in (missing.reply_text or "")

    unknown = asyncio.run(registry.dispatch("/set NOPE x", session_id=session_id))
    assert "ไม่รู้จัก" in (unknown.reply_text or "")

    bad = asyncio.run(
        registry.dispatch("/set THINKING_MODE banana", session_id=session_id)
    )
    assert "off, low, medium" in (bad.reply_text or "")

    boot_only = asyncio.run(registry.dispatch("/set APP_PORT 9999", session_id=session_id))
    assert "รีสตาร์ท" in (boot_only.reply_text or "")
    assert "APP_PORT" not in load_overrides()

    reset_res = asyncio.run(
        registry.dispatch("/set MODEL_NAME reset", session_id=session_id)
    )
    assert "รีเซ็ต" in (reset_res.reply_text or "")

    stored = _json.loads(
        Path(os.environ["SETTINGS_STORE_PATH"]).read_text(encoding="utf-8")
    )
    assert "MODEL_NAME" not in stored
    get_settings.cache_clear()


def test_settings_overlay_ignores_bad_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup_temp_env(tmp_path, monkeypatch)
    monkeypatch.setenv("MODEL_NAME", "test-model")  # Ensure model_name has a value
    store_path = tmp_path / "settings.json"
    store_path.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(store_path))
    get_settings.cache_clear()
    cfg = get_settings()
    assert cfg.model_name  # fell back to env, no crash

    store_path.write_text('{"NOT_A_SETTING": "x"}', encoding="utf-8")
    get_settings.cache_clear()
    assert get_settings() == cfg
    get_settings.cache_clear()


def test_provider_reasoning_effort_payload():
    from app.providers.bedrock_mantle import BedrockMantleProvider

    provider = BedrockMantleProvider(base_url="http://localhost:9", default_model="m")
    provider.reasoning_effort = "high"
    assert provider._thinking_payload() == {"reasoning_effort": "high"}
    provider.reasoning_effort = None
    assert provider._thinking_payload() == {}
