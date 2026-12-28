"""Pilot tests for the par TUI /workspace picker and session workspace APIs."""
from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import OptionList

from par.tui.app import ParTuiApp
from par.tui.screens import PickerScreen
from par.tui.widgets import AssistantTurnBlock

ROOT = Path(__file__).resolve().parents[1]


class WorkspaceClient:
    def __init__(self) -> None:
        self.current = {
            "effective": {
                "kind": "local",
                "node": None,
                "root": "/tmp/work",
                "display_uri": "/tmp/work",
                "is_default": True,
            }
        }
        self.set_calls: list[dict] = []
        self.reset_calls: list[str] = []
        self.fail_set: str | None = None

    def get_session(self, sid: str) -> dict:
        return {"session_id": sid, "last_event_id": 0, "title": "Demo"}

    def list_sessions(self) -> list[dict]:
        return [{"session_id": "s1", "title": "Demo"}]

    def get_workspace(self, session_id=None, target=None) -> dict:
        return self.current

    def get_costs(self, limit: int = 10) -> dict:
        return {}

    def list_models(self, base_url=None) -> list[dict]:
        return []

    def list_workspace_nodes(self, probe: bool = False) -> list[dict]:
        return [
            {"node_id": "local", "is_self": True, "host": "127.0.0.1"},
            {"node_id": "node-alpha", "is_self": False, "host": "10.0.0.5"},
        ]

    def list_workspace_bookmarks(self, target=None, session_id=None) -> dict:
        if target == "ssh:node-alpha":
            return {
                "target": target,
                "bookmarks": [
                    {"label": "App", "path": "/srv/app"},
                    {"label": "Logs", "path": "/var/log/app"},
                ],
            }
        return {
            "target": "local",
            "bookmarks": [
                {"label": "Work", "path": "/tmp/work"},
                {"label": "Docs", "path": "/tmp/docs"},
            ],
        }

    def set_session_workspace(
        self,
        session_id: str,
        *,
        kind: str,
        root: str,
        node: str | None = None,
        verify: bool = True,
    ) -> dict:
        if self.fail_set:
            raise RuntimeError(self.fail_set)
        self.set_calls.append(
            {
                "session_id": session_id,
                "kind": kind,
                "root": root,
                "node": node,
                "verify": verify,
            }
        )
        display = f"ssh://{node}:{root}" if kind == "ssh" and node else root
        self.current = {
            "effective": {
                "kind": kind,
                "node": node,
                "root": root,
                "display_uri": display,
                "is_default": False,
            }
        }
        return self.current

    def reset_session_workspace(self, session_id: str) -> dict:
        self.reset_calls.append(session_id)
        self.current = {
            "effective": {
                "kind": "local",
                "node": None,
                "root": "/home/demo",
                "display_uri": "/home/demo",
                "is_default": True,
            }
        }
        return self.current

    def iter_events(self, sid, after=0, follow=True, stop_event=None):
        if False:
            yield {}


async def _wait(pilot, app: ParTuiApp) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()


async def _choose(pilot, app: ParTuiApp, option_id: str) -> None:
    await pilot.pause()
    assert isinstance(app.screen, PickerScreen)
    options = app.screen.query_one("#picker-options", OptionList)
    for index, option in enumerate(options.options):
        if option.id == option_id:
            options.highlighted = index
            break
    else:
        raise AssertionError(f"option {option_id} not found")
    await pilot.pause()
    await pilot.press("enter")
    await _wait(pilot, app)


async def _submit(pilot, app: ParTuiApp, text: str) -> None:
    composer = app.query_one("#composer")
    composer.value = text
    await pilot.pause()
    await pilot.press("enter")
    await _wait(pilot, app)


def _notes(app: ParTuiApp) -> str:
    return "\n".join(
        block.text_content for block in app.query(AssistantTurnBlock)
    )


@pytest.mark.asyncio
async def test_workspace_picker_lists_current_bookmarks_nodes_and_binds_local():
    client = WorkspaceClient()
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.action_switch_workspace()
        await _wait(pilot, app)
        assert isinstance(app.screen, PickerScreen)
        options = app.screen.query_one("#picker-options", OptionList)
        ids = [option.id for option in options.options]
        labels = " ".join(str(option.prompt) for option in options.options)
        assert "Current workspace (active)" in labels and "/tmp/work" in labels
        assert "Reset to default workspace" in labels
        assert "local:/tmp/docs" in ids
        assert "ssh-node:node-alpha" in ids
        await _choose(pilot, app, "local:/tmp/docs")
        assert client.set_calls[-1] == {
            "session_id": "s1",
            "kind": "local",
            "root": "/tmp/docs",
            "node": None,
            "verify": True,
        }
        assert app.ui_state["workspace"] == "/tmp/docs"
        assert "Workspace set to `/tmp/docs`" in _notes(app)


@pytest.mark.asyncio
async def test_workspace_picker_ssh_node_opens_second_step_and_binds():
    client = WorkspaceClient()
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.action_switch_workspace()
        await _wait(pilot, app)
        await _choose(pilot, app, "ssh-node:node-alpha")
        assert isinstance(app.screen, PickerScreen)
        options = app.screen.query_one("#picker-options", OptionList)
        labels = " ".join(str(option.prompt) for option in options.options)
        ids = [option.id for option in options.options]
        assert "~ (Home)" in labels
        assert "ssh:node-alpha:~" in ids and "ssh:node-alpha:/srv/app" in ids
        await _choose(pilot, app, "ssh:node-alpha:/srv/app")
        assert client.set_calls[-1] == {
            "session_id": "s1",
            "kind": "ssh",
            "root": "/srv/app",
            "node": "node-alpha",
            "verify": True,
        }
        assert app.ui_state["workspace"] == "ssh://node-alpha:/srv/app"


@pytest.mark.asyncio
async def test_workspace_direct_local_path_argument():
    client = WorkspaceClient()
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await _submit(pilot, app, "/workspace /tmp/direct")
        assert client.set_calls[-1]["kind"] == "local"
        assert client.set_calls[-1]["root"] == "/tmp/direct"
        assert client.set_calls[-1]["node"] is None
        assert app.ui_state["workspace"] == "/tmp/direct"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "/workspace ssh://node-alpha:/srv/app",
        "/workspace ssh:node-alpha:/srv/app",
    ],
)
async def test_workspace_direct_ssh_argument(command):
    client = WorkspaceClient()
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await _submit(pilot, app, command)
        assert client.set_calls[-1]["kind"] == "ssh"
        assert client.set_calls[-1]["root"] == "/srv/app"
        assert client.set_calls[-1]["node"] == "node-alpha"
        assert app.ui_state["workspace"] == "ssh://node-alpha:/srv/app"


@pytest.mark.asyncio
async def test_workspace_reset_command():
    client = WorkspaceClient()
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await _submit(pilot, app, "/workspace reset")
        assert client.reset_calls == ["s1"]
        assert app.ui_state["workspace"] == "/home/demo"
        assert "Workspace reset to default" in _notes(app)


@pytest.mark.asyncio
async def test_workspace_api_error_is_rendered_in_chat():
    client = WorkspaceClient()
    client.fail_set = "remote unreachable"
    app = ParTuiApp(client, "s1", model="stub")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await _submit(pilot, app, "/workspace /tmp/broken")
        notes = _notes(app)
        assert "Workspace error" in notes
        assert "remote unreachable" in notes


def test_touched_par_files_and_workspace_test_stay_under_600_lines():
    paths = [
        ROOT / "par" / "workspace_api.py",
        ROOT / "par" / "client.py",
        ROOT / "par" / "tui" / "actions.py",
        ROOT / "par" / "tui" / "app.py",
        ROOT / "tests" / "test_par_tui_workspace.py",
    ]
    for path in paths:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines < 600, f"{path.relative_to(ROOT)} has {lines} lines"
