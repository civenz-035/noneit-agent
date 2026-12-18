"""Tests for approval modes (ask / auto_write / autopilot)."""
import asyncio

from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.agent import AgentLoop
from app.main import app
from app.providers.base import BaseProvider, ProviderMessage, ProviderResponse, ToolCall
from app.security.policy import RiskLevel, SecurityPolicy
from app.settings_store import clear_override


class _FakeProvider(BaseProvider):
    def __init__(self, tool_name: str):
        self.tool_name = tool_name
        self.calls = 0

    async def complete(
        self,
        messages,
        tools=None,
        model=None,
        temperature=0.7,
        max_tokens=4096,
        **kwargs,
    ):
        self.calls += 1
        if self.calls == 1:
            return ProviderResponse(
                message=ProviderMessage(
                    role="assistant",
                    content="",
                    tool_calls=[
                        ToolCall(id="tc_1", name=self.tool_name, arguments={"x": 1}),
                    ],
                ),
                model="fake",
                finish_reason="tool_calls",
            )
        return ProviderResponse(
            message=ProviderMessage(role="assistant", content="done", tool_calls=[]),
            model="fake",
            finish_reason="stop",
        )


def test_security_policy_from_settings_modes():
    ask = SecurityPolicy.from_settings("ask")
    assert ask.evaluate("read_file", RiskLevel.READ_ONLY) == "allow"
    assert ask.evaluate("write_file", RiskLevel.WRITE) == "require_approval"
    assert ask.evaluate("run_command", RiskLevel.DANGEROUS) == "require_approval"

    auto_write = SecurityPolicy.from_settings("auto_write")
    assert auto_write.evaluate("write_file", RiskLevel.WRITE) == "allow"
    assert auto_write.evaluate("run_command", RiskLevel.DANGEROUS) == "require_approval"

    autopilot = SecurityPolicy.from_settings("autopilot")
    assert autopilot.evaluate("write_file", RiskLevel.WRITE) == "allow"
    assert autopilot.evaluate("run_command", RiskLevel.DANGEROUS) == "allow"

    fallback = SecurityPolicy.from_settings("unknown_mode")
    assert fallback.require_approval_for == {RiskLevel.WRITE, RiskLevel.DANGEROUS}


def test_settings_approval_endpoints(monkeypatch, tmp_path):
    monkeypatch.setenv("SETTINGS_STORE_PATH", str(tmp_path / "settings.json"))
    get_settings.cache_clear()
    client = TestClient(app)

    r0 = client.get("/api/settings/approval")
    assert r0.status_code == 200
    assert r0.json()["mode"] == "ask"
    assert r0.json()["modes"] == ["ask", "auto_write", "autopilot"]

    r1 = client.post("/api/settings/approval", json={"mode": "autopilot"})
    assert r1.status_code == 200
    assert r1.json()["mode"] == "autopilot"
    assert r1.json()["source"] == "override"
    assert SecurityPolicy.from_settings().require_approval_for == set()

    r_bad = client.post("/api/settings/approval", json={"mode": "yolo"})
    assert r_bad.status_code == 400

    r_reset = client.post("/api/settings/approval", json={"reset": True})
    assert r_reset.status_code == 200
    assert r_reset.json()["mode"] == "ask"
    clear_override("APPROVAL_MODE")
    get_settings.cache_clear()


def test_agent_loop_respects_auto_write_and_autopilot():
    executed = []

    async def executor(call: ToolCall):
        executed.append(call.name)
        return "ok"

    def risk_lookup(name: str) -> RiskLevel:
        return RiskLevel.DANGEROUS if name == "run_command" else RiskLevel.WRITE

    async def _run():
        # auto_write: WRITE runs without approval, DANGEROUS pauses
        loop_aw_write = AgentLoop(
            provider=_FakeProvider("write_file"),
            tool_executor=executor,
            security_policy=SecurityPolicy.from_settings("auto_write"),
            tool_risk_lookup=risk_lookup,
        )
        res1 = await loop_aw_write.run("hi")
        assert res1.stop_reason == "final_answer"
        assert executed == ["write_file"]

        loop_aw_cmd = AgentLoop(
            provider=_FakeProvider("run_command"),
            tool_executor=executor,
            security_policy=SecurityPolicy.from_settings("auto_write"),
            tool_risk_lookup=risk_lookup,
        )
        res2 = await loop_aw_cmd.run("hi")
        assert res2.stop_reason == "awaiting_approval"

        # autopilot: DANGEROUS runs without approval
        loop_ap = AgentLoop(
            provider=_FakeProvider("run_command"),
            tool_executor=executor,
            security_policy=SecurityPolicy.from_settings("autopilot"),
            tool_risk_lookup=risk_lookup,
        )
        res3 = await loop_ap.run("hi")
        assert res3.stop_reason == "final_answer"
        assert executed == ["write_file", "run_command"]

    asyncio.run(_run())
