"""Voice phase 2: spoken-delivery persona merged into agent runs."""
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from app.api.routes.agent_shared import AgentRunRequest
from app.core import DEFAULT_SYSTEM_PROMPT
from app.core.voice_persona import VOICE_PERSONA_PROMPT, apply_voice_persona
from app.main import app
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse


def test_persona_is_appended_to_the_base_prompt():
    merged = apply_voice_persona("BASE RULES")
    assert merged.startswith("BASE RULES")
    assert merged.endswith(VOICE_PERSONA_PROMPT)
    assert "โหมดเสียง" in merged


def test_persona_application_is_idempotent():
    once = apply_voice_persona("BASE RULES")
    assert apply_voice_persona(once) == once


def test_contract_asks_for_a_polite_thai_closing():
    assert "ครับ" in VOICE_PERSONA_PROMPT
    assert "ค่ะ" in VOICE_PERSONA_PROMPT


def test_persona_becomes_the_prompt_when_base_is_empty():
    assert apply_voice_persona("   ") == VOICE_PERSONA_PROMPT


def test_typed_request_leaves_the_system_prompt_alone():
    request = AgentRunRequest(prompt="สวัสดี")
    assert request.voice_mode is False
    assert request.effective_system_prompt() == DEFAULT_SYSTEM_PROMPT


def test_voice_request_keeps_the_base_prompt_and_adds_the_contract():
    request = AgentRunRequest(prompt="สวัสดี", voice_mode=True)
    effective = request.effective_system_prompt()
    assert effective.startswith(DEFAULT_SYSTEM_PROMPT)
    assert VOICE_PERSONA_PROMPT in effective
    assert request.system_prompt == DEFAULT_SYSTEM_PROMPT


def test_voice_request_custom_prompt_is_preserved():
    request = AgentRunRequest(
        prompt="สวัสดี", system_prompt="CUSTOM BASE", voice_mode=True
    )
    effective = request.effective_system_prompt()
    assert effective.startswith("CUSTOM BASE")
    assert VOICE_PERSONA_PROMPT in effective


class CapturingStreamProvider(BaseProvider):
    """Records the messages the loop sends, then answers in one token."""

    default_model = "capture-voice-model"

    def __init__(self, captured: List[List[Dict[str, Any]]]):
        self.captured = captured

    async def complete(self, *args, **kwargs):
        raise AssertionError("complete_stream should be used when events are enabled")

    async def complete_stream(
        self,
        messages,
        tools=None,
        model=None,
        temperature=0.7,
        max_tokens=4096,
        on_delta=None,
        **kwargs,
    ):
        self.captured.append(messages)
        if on_delta is not None:
            await on_delta("ok")
        return ProviderResponse(
            message=ProviderMessage(role="assistant", content="ok"),
            model=self.default_model,
        )


def _stream_system_prompt(monkeypatch, prompt: str, voice_mode: bool) -> str:
    captured: List[List[Dict[str, Any]]] = []
    provider = CapturingStreamProvider(captured)

    monkeypatch.setattr(
        "app.api.routes.agent.BedrockMantleProvider", lambda: provider
    )
    client = TestClient(app)
    response = client.post(
        "/api/agent/run/stream",
        json={"prompt": prompt, "max_steps": 1, "voice_mode": voice_mode},
    )
    assert response.status_code == 200
    assert captured, "the route never called the provider"
    system = [m for m in captured[0] if m.get("role") == "system"]
    assert system, "no system message was sent to the provider"
    return system[0]["content"]


def test_stream_route_sends_the_voice_contract_only_when_asked(monkeypatch):
    typed = _stream_system_prompt(monkeypatch, "สวัสดี", False)
    assert VOICE_PERSONA_PROMPT not in typed

    spoken = _stream_system_prompt(monkeypatch, "สวัสดี", True)
    assert VOICE_PERSONA_PROMPT in spoken
    # The loop appends the skills index after the system prompt, so removing the
    # contract from the spoken prompt must reconstruct the typed prompt exactly.
    assert spoken.replace("\n\n" + VOICE_PERSONA_PROMPT, "", 1) == typed


def test_provider_context_is_not_lost_for_voice_runs(monkeypatch):
    spoken = _stream_system_prompt(monkeypatch, "สรุปสั้น ๆ", True)
    assert DEFAULT_SYSTEM_PROMPT in spoken
    assert spoken.index(DEFAULT_SYSTEM_PROMPT) < spoken.index(VOICE_PERSONA_PROMPT)
