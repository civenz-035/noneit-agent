"""Tests for update_plan tool and mid-run steering queue."""
import pytest

from app.core.steer_queue import SteerQueue, SteerQueueConfig, get_steer_queue
from app.tools.builtin.plan_tool import UpdatePlanTool


# --------------------------------------------------------------------------- #
# UpdatePlanTool tests
# --------------------------------------------------------------------------- #


@pytest.mark.unit
def test_update_plan_tool_is_registered_by_default():
    """UpdatePlanTool should be in the default registry."""
    from app.tools.builtin import create_default_registry

    registry = create_default_registry()
    tool = registry.get("update_plan")
    assert tool is not None
    assert isinstance(tool, UpdatePlanTool)


@pytest.mark.unit
def test_update_plan_tool_schema():
    """UpdatePlanTool should have the correct schema."""
    tool = UpdatePlanTool()
    schema = tool.to_openai_schema()

    assert schema["type"] == "function"
    assert schema["function"]["name"] == "update_plan"
    assert "steps" in schema["function"]["parameters"]["properties"]
    assert schema["function"]["parameters"]["required"] == ["steps"]


@pytest.mark.unit
def test_update_plan_tool_requires_no_approval():
    """UpdatePlanTool should be READ_ONLY risk level."""
    from app.security.policy import RiskLevel

    tool = UpdatePlanTool()
    assert tool.risk_level == RiskLevel.READ_ONLY


@pytest.mark.asyncio
@pytest.mark.unit
async def test_update_plan_tool_updates_tracker():
    """UpdatePlanTool should update the PlanTracker."""
    from app.core.plan_tracker import PlanTracker

    tracker = PlanTracker()
    tool = UpdatePlanTool(plan_tracker=tracker)

    result = await tool.invoke({
        "steps": [
            {"id": "step1", "title": "First step", "status": "done"},
            {"id": "step2", "title": "Second step", "status": "pending"},
        ]
    })

    assert "Plan updated" in result
    assert len(tracker.steps) == 2
    assert tracker.steps[0].id == "step1"
    assert tracker.steps[0].status == "done"
    assert tracker.steps[1].status == "pending"


@pytest.mark.asyncio
@pytest.mark.unit
async def test_update_plan_tool_without_tracker():
    """UpdatePlanTool should return error if no tracker is configured."""
    tool = UpdatePlanTool(plan_tracker=None)

    result = await tool.invoke({
        "steps": [{"id": "s1", "title": "Step", "status": "pending"}]
    })

    assert "Error" in result


@pytest.mark.asyncio
@pytest.mark.unit
async def test_update_plan_tool_emits_event():
    """UpdatePlanTool invocation should be compatible with event emission."""
    from app.core.plan_tracker import PlanTracker

    tracker = PlanTracker()
    tool = UpdatePlanTool(plan_tracker=tracker)

    # After update, to_event_payload should reflect the new state
    await tool.invoke({
        "steps": [{"id": "a", "title": "Alpha", "status": "in_progress"}]
    })

    payload = tracker.to_event_payload()
    assert "steps" in payload
    assert len(payload["steps"]) == 1
    assert payload["steps"][0]["id"] == "a"


# --------------------------------------------------------------------------- #
# SteerQueue tests
# --------------------------------------------------------------------------- #


@pytest.mark.unit
def test_steer_queue_config_defaults():
    """SteerQueueConfig should have sensible defaults."""
    config = SteerQueueConfig()
    assert config.max_text_length == 2000
    assert config.max_queued_items == 10


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_enqueue_and_drain():
    """SteerQueue should enqueue and drain messages."""
    queue = SteerQueue()
    run_id = "test-run-1"

    enqueued = await queue.enqueue(run_id, "First instruction")
    assert enqueued is True

    enqueued = await queue.enqueue(run_id, "Second instruction")
    assert enqueued is True

    messages = await queue.drain(run_id)
    assert len(messages) == 2
    assert messages[0] == "First instruction"
    assert messages[1] == "Second instruction"


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_drain_clears_queue():
    """SteerQueue.drain should remove all messages for the run_id."""
    queue = SteerQueue()
    run_id = "test-run-2"

    await queue.enqueue(run_id, "Test")

    messages = await queue.drain(run_id)
    assert len(messages) == 1

    # Second drain should return empty
    messages2 = await queue.drain(run_id)
    assert len(messages2) == 0


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_clear():
    """SteerQueue.clear should remove all messages without returning them."""
    queue = SteerQueue()
    run_id = "test-run-3"

    await queue.enqueue(run_id, "To be cleared")
    await queue.clear(run_id)

    messages = await queue.drain(run_id)
    assert len(messages) == 0


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_text_truncation():
    """SteerQueue should truncate text to max_text_length."""
    config = SteerQueueConfig(max_text_length=10, max_queued_items=5)
    queue = SteerQueue(config)
    run_id = "test-run-4"

    long_text = "This is a very long text that exceeds the limit"
    enqueued = await queue.enqueue(run_id, long_text)
    assert enqueued is True

    messages = await queue.drain(run_id)
    assert len(messages) == 1
    assert len(messages[0]) == 10
    assert messages[0] == "This is a "


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_max_items_cap():
    """SteerQueue should reject messages when queue is full."""
    config = SteerQueueConfig(max_text_length=100, max_queued_items=2)
    queue = SteerQueue(config)
    run_id = "test-run-5"

    assert await queue.enqueue(run_id, "msg1") is True
    assert await queue.enqueue(run_id, "msg2") is True
    assert await queue.enqueue(run_id, "msg3") is False  # Rejected

    messages = await queue.drain(run_id)
    assert len(messages) == 2


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_empty_text():
    """SteerQueue should reject empty or whitespace-only text."""
    queue = SteerQueue()
    run_id = "test-run-6"

    assert await queue.enqueue(run_id, "") is False
    assert await queue.enqueue(run_id, "   ") is False
    assert await queue.enqueue(run_id, None) is False


@pytest.mark.asyncio
@pytest.mark.unit
async def test_steer_queue_has_pending():
    """SteerQueue.has_pending should return correct status."""
    queue = SteerQueue()
    run_id = "test-run-7"

    assert await queue.has_pending(run_id) is False

    await queue.enqueue(run_id, "Test")
    assert await queue.has_pending(run_id) is True

    await queue.drain(run_id)
    assert await queue.has_pending(run_id) is False


@pytest.mark.unit
def test_get_steer_queue_singleton():
    """get_steer_queue should return a singleton instance."""
    q1 = get_steer_queue()
    q2 = get_steer_queue()
    assert q1 is q2


# --------------------------------------------------------------------------- #
# Steer API endpoint tests
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.integration
async def test_steer_endpoint_success():
    """Steer endpoint should queue message for active run."""
    import asyncio

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.lifecycle import get_run_manager

    client = TestClient(app)

    # Create a mock active run
    run_manager = get_run_manager()
    run_id = "test-active-run"
    cancel_event = asyncio.Event()

    # Create a dummy task that never completes
    async def _dummy():
        await asyncio.sleep(100)

    task = asyncio.create_task(_dummy())
    run_manager.register(run_id, task, cancel_event, session_id="test-session")

    try:
        # Auth is required; use admin token
        response = client.post(
            f"/api/agent/runs/{run_id}/steer",
            json={"text": "Please focus on the database schema"},
            headers={"Authorization": "Bearer test-admin-token"},
        )
        # May fail auth in test env; check for expected behavior pattern
        if response.status_code == 200:
            data = response.json()
            assert data["queued"] is True
            assert data["run_id"] == run_id
        elif response.status_code in (401, 403):
            pytest.skip("Auth not available in test environment")
        else:
            pytest.fail(f"Unexpected status: {response.status_code}")
    finally:
        task.cancel()
        run_manager.unregister(run_id)


@pytest.mark.asyncio
@pytest.mark.integration
async def test_steer_endpoint_no_active_run():
    """Steer endpoint should return 404 for non-existent run."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)

    response = client.post(
        "/api/agent/runs/nonexistent-run/steer",
        json={"text": "Test"},
        headers={"Authorization": "Bearer test-admin-token"},
    )

    if response.status_code in (401, 403):
        pytest.skip("Auth not available in test environment")

    assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.integration
async def test_steer_endpoint_empty_text():
    """Steer endpoint should reject empty text."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)

    response = client.post(
        "/api/agent/runs/some-run/steer",
        json={"text": ""},
        headers={"Authorization": "Bearer test-admin-token"},
    )

    if response.status_code in (401, 403):
        pytest.skip("Auth not available in test environment")

    assert response.status_code == 400


# --------------------------------------------------------------------------- #
# Integration: agent_runs._drain_steer_messages
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.unit
async def test_drain_steer_messages_injects_into_messages():
    """AgentRunMixin._drain_steer_messages should inject steering text."""
    from app.core.agent_runs import AgentRunMixin

    class MockAgent(AgentRunMixin):
        def __init__(self):
            self.run_id = "test-drain-run"
            self.on_event = None

        async def _emit(self, event, step_number=0, **data):
            pass

    agent = MockAgent()
    messages = []
    queue = get_steer_queue()
    await queue.clear(agent.run_id)

    # Enqueue a message
    await queue.enqueue(agent.run_id, "Focus on step 2")

    # Drain it
    injected = await agent._drain_steer_messages(agent.run_id, messages, 1)

    assert injected is True
    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    assert "Steering instruction" in messages[0]["content"]
    assert "Focus on step 2" in messages[0]["content"]

    # Queue should be cleared after drain
    assert await queue.has_pending(agent.run_id) is False


@pytest.mark.asyncio
@pytest.mark.unit
async def test_drain_steer_messages_returns_false_when_empty():
    """AgentRunMixin._drain_steer_messages should return False when empty."""
    from app.core.agent_runs import AgentRunMixin

    class MockAgent(AgentRunMixin):
        def __init__(self):
            self.run_id = "test-empty-run"
            self.on_event = None

        async def _emit(self, event, step_number=0, **data):
            pass

    agent = MockAgent()
    messages = []
    queue = get_steer_queue()
    await queue.clear(agent.run_id)

    injected = await agent._drain_steer_messages(agent.run_id, messages, 1)

    assert injected is False
    assert len(messages) == 0


# --------------------------------------------------------------------------- #
# shared_turn._translate_event for steer_applied
# --------------------------------------------------------------------------- #


@pytest.mark.unit
def test_translate_event_steer_applied():
    """_translate_event should handle steer_applied event."""
    from app.core.shared_turn import _translate_event
    from app.core.types import AgentEvent

    event = AgentEvent(
        event="steer_applied",
        step_number=3,
        data={"text": "Focus on the API", "count": 1},
    )

    result = _translate_event(event)

    assert result is not None
    assert result[0] == "steer_applied"
    assert result[1]["text"] == "Focus on the API"
    assert result[1]["step"] == 3
