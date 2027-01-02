"""Tests for RunGuard state persistence and cost budget features."""
import pytest
from typing import Any, Dict, List
from app.core.run_guards import RunGuard
from app.core.types import AgentResult
from app.providers.base import ToolCall
from app.security.approvals import PendingApproval


class MockToolCall(ToolCall):
    def __init__(self, name: str, arguments: Dict[str, Any]):
        super().__init__(id=f"call_{name}", name=name, arguments=arguments)


def test_run_guard_to_from_state():
    """Test RunGuard state serialization and deserialization."""
    # Create a RunGuard with some state
    guard = RunGuard(max_run_cost_usd=1.0, cost_warn_ratio=0.8)
    guard._error_streak = 3
    guard._last_signature = ("test_tool", '{"arg": "value"}')
    guard._repeat_count = 2
    guard._accumulated_cost_usd = 0.5
    guard._cost_warning_emitted = True
    
    # Serialize to state
    state = guard.to_state()
    
    # Create a new guard from state
    new_guard = RunGuard.from_state(state, max_run_cost_usd=1.0, cost_warn_ratio=0.8)
    
    # Verify state is preserved
    assert new_guard._error_streak == 3
    assert new_guard._last_signature == ("test_tool", '{"arg": "value"}')
    assert new_guard._repeat_count == 2
    assert new_guard._accumulated_cost_usd == 0.5
    assert new_guard._cost_warning_emitted == True
    assert new_guard.max_run_cost_usd == 1.0
    assert new_guard.cost_warn_ratio == 0.8


def test_run_guard_cost_accumulation():
    """Test RunGuard cost accumulation and budget enforcement."""
    guard = RunGuard(max_run_cost_usd=1.0, cost_warn_ratio=0.8)
    
    # Below threshold - no warning
    result = guard.accumulate_cost(0.7)
    assert result is None
    assert guard._accumulated_cost_usd == 0.7
    
    # At warning threshold - warning emitted once
    result = guard.accumulate_cost(0.15)  # Total: 0.85 (85% of 1.0)
    assert result is not None
    assert result[0] == "cost_warning"
    assert "approaching budget limit" in result[1]
    assert guard._cost_warning_emitted == True
    
    # Above threshold after warning - no duplicate warning
    result = guard.accumulate_cost(0.1)
    assert result is None  # No duplicate warning
    assert guard._accumulated_cost_usd == 0.95
    
    # Exceed budget - stop
    result = guard.accumulate_cost(0.1)
    assert result is not None
    assert result[0] == "budget_exceeded"
    assert "budget exceeded" in result[1]


def test_run_guard_fresh_run_isolation():
    """Fresh runs must start with a clean RunGuard."""
    # Create a guard with dirty state
    guard = RunGuard()
    guard._error_streak = 5
    guard._last_signature = ("test", "{}")
    guard._repeat_count = 10
    guard._accumulated_cost_usd = 100.0
    guard._cost_warning_emitted = True
    
    # Serialize to state
    state = guard.to_state()
    
    # Create a fresh agent result with this state
    result = AgentResult(
        answer="test",
        stop_reason="final_answer",
        total_steps=1,
        model="test",
        run_guard_state=state
    )
    
    # Create a new guard for a fresh run (no state passed)
    fresh_guard = RunGuard.from_state({}, max_run_cost_usd=1.0, cost_warn_ratio=0.8)
    
    # Verify it's clean
    assert fresh_guard._error_streak == 0
    assert fresh_guard._last_signature is None
    assert fresh_guard._repeat_count == 0
    assert fresh_guard._accumulated_cost_usd == 0.0
    assert fresh_guard._cost_warning_emitted == False


def test_pending_approval_run_guard_state():
    """Test run_guard_state persistence in PendingApproval."""
    tool_calls = [MockToolCall("test_tool", {"key": "value"})]
    
    # Create a pending approval with run_guard_state
    state_dict = {
        "error_streak": 2,
        "last_signature": ("test_tool", '{"key": "value"}'),
        "repeat_count": 1,
        "accumulated_cost_usd": 0.75,
        "cost_warning_emitted": False
    }
    
    pending = PendingApproval(
        run_id="test_run",
        session_id="test_session",
        system_prompt="test prompt",
        model="test_model",
        max_steps=10,
        current_step=5,
        messages=[],
        pending_tool_calls=tool_calls,
        steps=[],
        run_guard_state=state_dict
    )
    
    # Verify the state is preserved
    assert pending.run_guard_state is not None
    assert pending.run_guard_state["error_streak"] == 2
    assert pending.run_guard_state["accumulated_cost_usd"] == 0.75
    
    # Test round-trip through serialization
    json_data = pending.model_dump()
    restored = PendingApproval(**json_data)
    
    assert restored.run_guard_state is not None
    assert restored.run_guard_state["error_streak"] == 2
    assert restored.run_guard_state["accumulated_cost_usd"] == 0.75


def test_run_guard_pause_resume_cost_carry():
    """Accumulated cost must carry across pause/resume."""
    guard = RunGuard(max_run_cost_usd=5.0, cost_warn_ratio=0.8)
    
    # Accumulate some cost
    guard.accumulate_cost(2.0)
    assert guard._accumulated_cost_usd == 2.0
    
    # Save state
    state = guard.to_state()
    
    # Resume with new guard
    resumed_guard = RunGuard.from_state(state, max_run_cost_usd=5.0, cost_warn_ratio=0.8)
    
    # Verify cost carried over
    assert resumed_guard._accumulated_cost_usd == 2.0
    
    # Continue accumulating (but stay below warning threshold)
    result = resumed_guard.accumulate_cost(1.5)  # Total: 3.5 (below 80% of 5.0 = 4.0)
    assert result is None  # Still below budget and warning threshold
    
    # Cross warning threshold
    result = resumed_guard.accumulate_cost(1.0)  # Total: 4.5 (above 80% of 5.0 = 4.0)
    assert result is not None
    assert result[0] == "cost_warning"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])