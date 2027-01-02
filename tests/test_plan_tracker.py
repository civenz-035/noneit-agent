"""Tests for PlanTracker functionality."""
import pytest
from app.core.plan_tracker import PlanTracker, PlanStep


def test_plan_tracker_crud():
    """Test PlanTracker create, read, update, delete operations."""
    # Create a plan
    steps_data = [
        {"id": "1", "title": "Step 1", "status": "pending"},
        {"id": "2", "title": "Step 2", "status": "pending"},
        {"id": "3", "title": "Step 3", "status": "pending"}
    ]
    
    tracker = PlanTracker(steps_data)
    
    # Verify steps were added
    assert len(tracker.steps) == 3
    assert tracker.steps[0].id == "1"
    assert tracker.steps[0].title == "Step 1"
    assert tracker.steps[0].status == "pending"
    
    # Update a step
    result = tracker.update_step("2", "in_progress")
    assert result == True
    assert tracker.steps[1].id == "2"
    assert tracker.steps[1].status == "in_progress"
    
    # Try to update non-existent step
    result = tracker.update_step("999", "done")
    assert result == False
    
    # Get progress
    progress = tracker.get_progress()
    assert progress["pending"] == 2
    assert progress["in_progress"] == 1
    assert progress["done"] == 0


def test_plan_tracker_round_trip():
    """Test PlanTracker serialization round-trip."""
    # Create a plan with various statuses
    steps = [
        PlanStep(id="1", title="Setup", status="done"),
        PlanStep(id="2", title="Processing", status="in_progress"),
        PlanStep(id="3", title="Cleanup", status="pending", note="Will do later")
    ]
    
    tracker = PlanTracker(steps)
    
    # Serialize to dict
    data = tracker.to_dict()
    
    # Create new tracker from dict
    new_tracker = PlanTracker.from_dict(data)
    
    # Verify data matches
    assert len(new_tracker.steps) == 3
    assert new_tracker.steps[0].id == "1"
    assert new_tracker.steps[0].status == "done"
    assert new_tracker.steps[1].status == "in_progress"
    assert new_tracker.steps[2].status == "pending"
    assert new_tracker.steps[2].note == "Will do later"


def test_plan_tracker_event_payload():
    """Test PlanTracker event payload formatting."""
    steps = [
        PlanStep(id="1", title="Step 1", status="pending"),
        PlanStep(id="2", title="Step 2", status="in_progress")
    ]
    
    tracker = PlanTracker(steps)
    payload = tracker.to_event_payload()
    
    # Verify payload structure
    assert "steps" in payload
    assert len(payload["steps"]) == 2
    assert payload["steps"][0]["id"] == "1"
    assert payload["steps"][1]["status"] == "in_progress"


def test_plan_tracker_tool_matching():
    """Test PlanTracker tool call matching."""
    steps = [
        PlanStep(id="1", title="Create file", status="pending"),
        PlanStep(id="2", title="Read database", status="pending"),
        PlanStep(id="3", title="Send email", status="pending")
    ]
    
    tracker = PlanTracker(steps)
    
    # Match tool call to step (matching is case-insensitive and works with partial matches)
    step_id = tracker.apply_plan_tool_call("create", {})  # Partial match with "Create file"
    assert step_id == "1"
    assert tracker.steps[0].status == "in_progress"
    
    # Non-matching tool call
    step_id = tracker.apply_plan_tool_call("unknown_tool", {})
    assert step_id is None
    # No step statuses should have changed except the first one
    assert tracker.steps[0].status == "in_progress"
    assert tracker.steps[1].status == "pending"
    assert tracker.steps[2].status == "pending"


def test_plan_tracker_get_active_step():
    """Test getting active step title."""
    steps = [
        PlanStep(id="1", title="Step 1", status="done"),
        PlanStep(id="2", title="Step 2", status="in_progress"),
        PlanStep(id="3", title="Step 3", status="pending")
    ]
    
    tracker = PlanTracker(steps)
    
    # Should return in_progress step
    active = tracker.get_active_step_title()
    assert active == "Step 2"
    
    # Change to no in_progress steps
    tracker.update_step("2", "done")
    active = tracker.get_active_step_title()
    assert active == "Step 3"  # First pending step
    
    # All steps done
    tracker.update_step("3", "done")
    active = tracker.get_active_step_title()
    assert active is None


def test_plan_tracker_empty_plan():
    """Test PlanTracker with empty plan."""
    tracker = PlanTracker([])
    
    # Should handle empty plan gracefully
    assert len(tracker.steps) == 0
    progress = tracker.get_progress()
    assert all(count == 0 for count in progress.values())
    
    active = tracker.get_active_step_title()
    assert active is None
    
    payload = tracker.to_event_payload()
    assert payload["steps"] == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])