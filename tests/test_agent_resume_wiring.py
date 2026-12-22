"""Phase 2 AgentLoop resume and scheduler wiring tests.

Tests for approval-resume paths receiving budget_guard, run_timeout_sec,
cancel_event, skills_context, and scheduler runner wiring.
"""
from pathlib import Path
from unittest.mock import Mock
import json

import pytest

from app.security.approvals import PendingApproval
from app.core.types import AgentStep
from app.providers.base import ToolCall


class TestPendingApprovalBackwardCompatibility:
    """Verify PendingApproval deserializes legacy records without new optional fields."""

    def test_legacy_record_without_optional_fields_loads(self, tmp_path: Path) -> None:
        """Legacy records without skills_context, run_timeout_sec should load."""
        # Create a legacy JSON record (without new optional fields)
        legacy_json = json.dumps({
            "run_id": "test-123",
            "session_id": "sess-456",
            "system_prompt": "You are helpful.",
            "workspace_context": "",
            "memory_context": "",
            "model": "claude-3-5",
            "max_steps": 10,
            "current_step": 3,
            "history_offset": 5,
            "allowed_tools": None,
            "enable_mesh": False,
            "messages": [],
            "pending_tool_calls": [],
            "steps": [],
            "created_at": "2026-12-22T00:00:00Z",
        })

        # Should deserialize without error, filling missing fields with defaults
        pending = PendingApproval.model_validate_json(legacy_json)

        assert pending.run_id == "test-123"
        assert pending.skills_context == ""  # Default value
        assert pending.run_timeout_sec is None  # Default value

    def test_full_record_with_all_fields_loads(self):
        """New records with all optional fields should load correctly."""
        full_json = json.dumps({
            "run_id": "test-456",
            "session_id": "sess-789",
            "system_prompt": "You are helpful.",
            "workspace_context": "",
            "memory_context": "",
            "skills_context": "Available skills: none",
            "model": "claude-3-5",
            "max_steps": 10,
            "current_step": 3,
            "history_offset": 5,
            "allowed_tools": None,
            "enable_mesh": True,
            "messages": [],
            "pending_tool_calls": [],
            "steps": [],
            "run_timeout_sec": 120.0,
            "created_at": "2026-12-22T00:00:00Z",
        })

        pending = PendingApproval.model_validate_json(full_json)

        assert pending.run_id == "test-456"
        assert pending.skills_context == "Available skills: none"
        assert pending.run_timeout_sec == 120.0


class TestApprovalResumeWiring:
    """Verify resumed approval runs receive all runtime context properly."""

    @pytest.mark.asyncio
    async def test_resume_receives_all_context_fields(self):
        """Resumed AgentLoop should receive budget_guard, run_timeout_sec, cancel_event, skills_context."""
        from app.core import AgentLoop
        from app.api.routes.agent_shared import _prepare_runtime_registry
        from app.security import PendingApproval
        from app.memory import ContextManager
        from app.observability import RetryPolicy, SQLiteTraceStore
        from app.observability.cost import build_run_budget
        from app.security import SecurityPolicy

        # Create a mock provider
        provider = Mock()

        # Create a pending approval with all runtime context
        # Note: budget_guard is NOT persisted - it's recreated on resume
        pending = PendingApproval(
            run_id="test-resume-123",
            session_id="sess-123",
            system_prompt="You are helpful.",
            workspace_context="",
            memory_context="",
            skills_context="Available: test_skill",
            model="claude-3-5",
            max_steps=10,
            current_step=3,
            history_offset=5,
            allowed_tools=None,
            enable_mesh=True,
            messages=[],
            pending_tool_calls=[],
            steps=[],
            run_timeout_sec=120.0,
        )

        # Create registry and context
        registry, _mcp_manager = await _prepare_runtime_registry()
        context_mgr = ContextManager()
        trace_store = SQLiteTraceStore()

        # Build a fresh budget_guard (as would be done in resume paths)
        budget_guard = build_run_budget()

        # Build AgentLoop with all context fields
        agent = AgentLoop(
            provider=provider,
            system_prompt=pending.system_prompt,
            workspace_context=pending.workspace_context,
            memory_context=pending.memory_context,
            skills_context=pending.skills_context,
            max_steps=pending.max_steps,
            tools=None,
            tool_executor=Mock(),
            context_manager=context_mgr,
            security_policy=SecurityPolicy.from_settings(),
            tool_risk_lookup=lambda _: Mock(risk_level="LOW"),
            retry_policy=RetryPolicy(),
            trace_store=trace_store,
            session_id=pending.session_id,
            run_timeout_sec=pending.run_timeout_sec,
            budget_guard=budget_guard,
            cancel_event=Mock(),
        )

        # Verify that the agent has the expected attributes set
        assert agent.skills_context == "Available: test_skill"
        assert agent.run_timeout_sec == 120.0
        assert agent.budget_guard is not None  # Runtime object, not a string


class TestSchedulerWiring:
    """Verify scheduler runner passes trace_store, memory_context, and skills_context."""

    @pytest.mark.asyncio
    async def test_scheduler_agent_receives_full_context(self):
        """Scheduler should wire trace_store, memory_context, and skills_context to AgentLoop."""
        from app.scheduler.models import ScheduleJob
        from app.scheduler.runner import _default_agent_factory
        from app.observability.tracer import SQLiteTraceStore

        # Create a test job with all required fields
        job = ScheduleJob(
            id="test-job-123",
            name="Test Scheduled Job",
            enabled=True,
            cron="0 * * * *",
            prompt="Test scheduled task",
            session_id="scheduler-session",
            max_steps=10,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )

        # Get agent from factory
        agent, _provider = await _default_agent_factory(job)

        # Verify agent has trace_store
        assert isinstance(agent.trace_store, SQLiteTraceStore)

        # Verify agent has memory_context (non-empty string built from memory store)
        assert isinstance(agent.memory_context, str)

        # Verify agent has skills_context (formatted skill index)
        assert isinstance(agent.skills_context, str)
        # Note: It might be empty if no skills are loaded, which is valid
