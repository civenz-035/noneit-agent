"""Tests for pricing, the cost ledger, budget caps and the cost endpoints."""
import asyncio
import json
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.agent import AgentLoop
from app.main import app
from app.observability.cost import (
    CostLedger,
    RunBudget,
    check_day_budget,
    estimate_cost,
    load_prices,
    price_for,
)
from app.providers.base import (
    BaseProvider,
    ProviderMessage,
    ProviderResponse,
    ToolCall,
)


class ScriptedProvider(BaseProvider):
    default_model = "priced-model"

    def __init__(self, responses: List[ProviderResponse]):
        self._responses = list(responses)
        self.calls = 0

    async def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> ProviderResponse:
        self.calls += 1
        return self._responses.pop(0)


def reply(text: str, prompt: int = 1000, completion: int = 500) -> ProviderResponse:
    return ProviderResponse(
        message=ProviderMessage(role="assistant", content=text),
        model="priced-model",
        finish_reason="stop",
        usage={
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
        },
    )


@pytest.fixture
def priced_env(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "MODEL_PRICES_JSON",
        json.dumps({"priced-model": {"input": 1.0, "output": 2.0}}),
    )
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_estimate_cost_uses_configured_prices(priced_env):
    prices = load_prices()
    assert prices["priced-model"] == (1.0, 2.0)
    # 1M input tokens = $1, 1M output = $2.
    assert estimate_cost("priced-model", 1_000_000, 0, prices) == 1.0
    assert estimate_cost("priced-model", 0, 1_000_000, prices) == 2.0
    assert estimate_cost("priced-model", 1000, 500, prices) == pytest.approx(0.002)
    assert estimate_cost("unknown-model", 1_000_000, 1_000_000, prices) == 0.0
    assert price_for("priced-model-v2", prices) == (1.0, 2.0)


def test_invalid_price_json_is_ignored(monkeypatch):
    monkeypatch.setenv("MODEL_PRICES_JSON", "{not json")
    get_settings.cache_clear()
    try:
        assert load_prices() == {}
    finally:
        get_settings.cache_clear()


def test_run_budget_enforces_tokens_and_cost():
    budget = RunBudget(max_tokens=100, max_cost_usd=0.0)
    assert budget.charge(40, 10) is True
    assert budget.charge(40, 10) is True
    assert budget.total_tokens == 100
    assert budget.charge(1, 0) is False
    assert "token budget exceeded" in budget.exceeded_reason
    assert "งบ" in budget.message

    priced = RunBudget(
        model="priced-model", max_cost_usd=0.0003, prices={"priced-model": (1.0, 0.0)}
    )
    assert priced.charge(100, 0) is True  # $0.0001
    assert priced.charge(200, 0) is False  # over $0.0003
    assert "cost budget exceeded" in priced.exceeded_reason

    unlimited = RunBudget(max_tokens=0, max_cost_usd=0.0)
    assert unlimited.charge(10_000_000, 10_000_000) is True


def test_cost_ledger_totals_and_idempotency(tmp_path):
    ledger = CostLedger(db_path=tmp_path / "traces.db")
    ledger.record(
        trace_id="t1",
        session_id="s1",
        model="m",
        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        cost_usd=0.001,
    )
    ledger.record(
        trace_id="t1",
        session_id="s1",
        model="m",
        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        cost_usd=0.001,
    )
    ledger.record(
        trace_id="t2",
        session_id=None,
        model="m",
        usage={"prompt_tokens": 1, "completion_tokens": 2},
        cost_usd=0.0002,
    )
    totals = ledger.day_totals()
    assert totals["runs"] == 2
    assert totals["total_tokens"] == 18
    assert totals["cost_usd"] == pytest.approx(0.0012)
    recent = ledger.recent(10)
    assert [row["trace_id"] for row in recent] == ["t2", "t1"]


def test_check_day_budget_denies_when_cap_reached(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("MAX_DAY_TOKENS", "10")
    monkeypatch.setenv("MAX_DAY_COST_USD", "0.5")
    get_settings.cache_clear()
    try:
        ledger = CostLedger(db_path=tmp_path / "traces.db")
        assert check_day_budget(ledger).allowed is True

        ledger.record(
            trace_id="t1",
            session_id=None,
            model="m",
            usage={"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
            cost_usd=0.6,
        )
        decision = check_day_budget(ledger)
        assert decision.allowed is False
        assert "daily token budget" in decision.reason
    finally:
        get_settings.cache_clear()


def test_agent_loop_stops_when_budget_crossed():
    tool_calls = [
        ToolCall(id="c1", name="calculator", arguments={"expression": "2+2"}),
    ]
    provider = ScriptedProvider(
        [
            ProviderResponse(
                message=ProviderMessage(role="assistant", content="", tool_calls=tool_calls),
                model="priced-model",
                finish_reason="tool_calls",
                usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            ),
            reply("should never be requested"),
        ]
    )
    executed = []

    async def execute(call):
        executed.append(call.name)
        return "4"

    agent = AgentLoop(
        provider=provider,
        max_steps=3,
        tool_executor=execute,
        budget_guard=RunBudget(model="priced-model", max_tokens=10),
    )
    result = asyncio.run(agent.run(user_input="what is 2+2"))
    assert result.stop_reason == "budget_exceeded"
    assert executed == []
    assert provider.calls == 1
    assert "งบ" in result.answer


def test_costs_endpoint_reports_totals(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("MAX_RUN_TOKENS", "1234")
    get_settings.cache_clear()
    try:
        ledger = CostLedger()
        ledger.record(
            trace_id="t1",
            session_id="s1",
            model="m",
            usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            cost_usd=0.0,
        )
        with TestClient(app) as client:
            response = client.get("/api/agent/costs")
        assert response.status_code == 200
        payload = response.json()
        assert payload["today"]["total_tokens"] == 15
        assert payload["recent"][0]["trace_id"] == "t1"
        assert payload["limits"]["max_run_tokens"] == 1234
    finally:
        get_settings.cache_clear()


def test_run_endpoint_returns_429_when_day_budget_spent(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("MAX_DAY_TOKENS", "10")
    get_settings.cache_clear()
    try:
        CostLedger().record(
            trace_id="spent",
            session_id=None,
            model="m",
            usage={"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10},
            cost_usd=0.0,
        )
        with TestClient(app) as client:
            response = client.post("/api/agent/run", json={"prompt": "hello"})
        assert response.status_code == 429
        assert "daily token budget" in response.json()["detail"]
    finally:
        get_settings.cache_clear()
