"""Shared-turn and session-isolation workspace tests."""
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api.routes import agent as agent_facade
from app.api.routes import agent_run, workspace_shared
from app.config import get_settings
from app.main import app
from app.memory import SQLiteSessionStore
from app.workspace import (
    LocalWorkspaceBackend,
    close_shared_ssh_pool,
    get_shared_ssh_pool,
)
from tests.test_session_workspace import (
    FakeSSHBackend,
    _register_linux_worker,
    isolated_env,
)


def test_agent_run_session_isolation(isolated_env, monkeypatch: pytest.MonkeyPatch):
    tmp_path, ws_root, sessions_db = isolated_env
    local_a = tmp_path / "folder_a"
    local_a.mkdir()
    (local_a / "a.txt").write_text("from A", encoding="utf-8")

    _register_linux_worker(monkeypatch)
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace("session_a", {"kind": "local", "node": None, "root": str(local_a)})
    store.set_session_workspace("session_b", {"kind": "ssh", "node": "linux-worker", "root": "/srv/b"})

    fake_ssh_b = FakeSSHBackend("linux-worker", "/srv/b")
    monkeypatch.setattr(
        workspace_shared,
        "create_workspace_backend",
        lambda target, **_kwargs: fake_ssh_b
        if target.kind == "ssh"
        else LocalWorkspaceBackend(Path(target.root)),
    )

    captured = []

    class DummyProvider:
        reasoning_effort = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class DummyResult:
        def __init__(self):
            self.answer = "ok"
            self.stop_reason = "completed"
            self.total_steps = 1
            self.model = "dummy-model"
            self.trace_id = "t1"
            self.usage = {}
            self.pending_tool_calls = []
            self.steps = []
            self.messages = [{"role": "system", "content": ""}, {"role": "user", "content": "hi"}]

    class DummyAgentLoop:
        def __init__(self, **kwargs):
            captured.append(kwargs["workspace_context"])
            self.context_history_count = 0

        async def run(self, **_kwargs):
            return DummyResult()

    captured_backends = []

    async def _fake_prepare_registry(memory_store=None, session_id=None, skill_registry=None, workspace_backend=None):
        captured_backends.append((session_id, workspace_backend.kind, workspace_backend.display_uri))

        class _DummyReg:
            def list_tools(self):
                return []

            def get(self, _name):
                return None

            def to_openai_tools(self, allowed_names=None):
                return []

            async def execute(self, call, allowed_names=None):
                return ""

        class _DummyMCP:
            async def close_all(self):
                return None

        return _DummyReg(), _DummyMCP()

    monkeypatch.setattr(agent_facade, "BedrockMantleProvider", DummyProvider)
    monkeypatch.setattr(agent_run, "AgentLoop", DummyAgentLoop)
    monkeypatch.setattr(agent_run, "_prepare_runtime_registry", _fake_prepare_registry)

    with TestClient(app) as client:
        r1 = client.post("/api/agent/run", json={"prompt": "hi", "session_id": "session_a"})
        r2 = client.post("/api/agent/run", json={"prompt": "hi", "session_id": "session_b"})
        assert r1.status_code == 200
        assert r2.status_code == 200

    assert captured_backends[0] == ("session_a", "local", str(local_a))
    assert captured_backends[1] == ("session_b", "ssh", "ssh://linux-worker:/srv/b")
    assert "do NOT wrap commands in `ssh`" not in captured[0]
    assert "do NOT wrap commands in `ssh`" in captured[1]
    # Global WORKSPACE_ROOT was never mutated.
    assert get_settings().workspace_root.resolve() == ws_root.resolve()


@pytest.mark.asyncio
async def test_shared_pool_singleton_and_close():
    p1 = get_shared_ssh_pool()
    p2 = get_shared_ssh_pool()
    assert p1 is p2
    await close_shared_ssh_pool()
    p3 = get_shared_ssh_pool()
    assert p3 is not p1
    await close_shared_ssh_pool()


def test_bound_ssh_node_missing_from_mesh_gives_clear_error(isolated_env):
    _tmp_path, _ws_root, sessions_db = isolated_env
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace(
        "sess-ghost", {"kind": "ssh", "node": "ghost-node", "root": "/srv/app"}
    )
    with pytest.raises(ValueError, match="ghost-node.*not in the node mesh"):
        workspace_shared.resolve_session_backend("sess-ghost", session_store=store)


def _set_shared_turn_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMORY_DB_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("APPROVALS_DB_PATH", str(tmp_path / "approvals.db"))
    monkeypatch.setenv("TRACES_DB_PATH", str(tmp_path / "traces.db"))
    monkeypatch.setenv("COST_LEDGER_DB_PATH", str(tmp_path / "costs.db"))
    monkeypatch.setenv("PROMPTS_DIR", str(tmp_path / "prompts"))
    monkeypatch.setenv("COMMANDS_DIR", str(tmp_path / "commands"))
    monkeypatch.setenv("TOOLS_DB_PATH", str(tmp_path / "tools.db"))
    monkeypatch.setenv("AUTO_MEMORY_ENABLED", "false")
    get_settings.cache_clear()


def _patch_shared_turn_doubles(monkeypatch: pytest.MonkeyPatch):
    from app.api.routes import agent as agent_facade
    from app.api.routes import agent_shared
    from app.core import shared_turn as shared_turn_module

    captured = {"contexts": [], "backends": []}

    class DummyProvider:
        reasoning_effort = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class DummyResult:
        def __init__(self):
            self.answer = "ok"
            self.stop_reason = "completed"
            self.total_steps = 1
            self.model = "dummy-model"
            self.trace_id = "trace-shared"
            self.usage = {}
            self.pending_tool_calls = []
            self.steps = []
            self.messages = [
                {"role": "system", "content": ""},
                {"role": "user", "content": "pwd"},
                {"role": "assistant", "content": "ok"},
            ]

    class DummyAgentLoop:
        def __init__(self, **kwargs):
            captured["contexts"].append(kwargs["workspace_context"])
            self.context_history_count = 0

        async def run(self, **_kwargs):
            return DummyResult()

        async def resume(self, **_kwargs):
            return DummyResult()

    class DummyRegistry:
        def list_tools(self):
            return ["run_command"]

        def get(self, _name):
            return None

        def to_openai_tools(self, allowed_names=None):
            return [
                {
                    "type": "function",
                    "function": {"name": "run_command", "parameters": {}},
                }
            ]

        async def execute(self, call, allowed_names=None):
            return ""

    class DummyMCP:
        async def close_all(self):
            return None

    async def _fake_prepare_registry(
        memory_store=None, session_id=None, skill_registry=None, workspace_backend=None
    ):
        captured["backends"].append(
            (session_id, workspace_backend.kind, workspace_backend.display_uri)
        )
        return DummyRegistry(), DummyMCP()

    monkeypatch.setattr(agent_facade, "BedrockMantleProvider", DummyProvider)
    monkeypatch.setattr(agent_shared, "_prepare_runtime_registry", _fake_prepare_registry)
    monkeypatch.setattr(shared_turn_module, "AgentLoop", DummyAgentLoop)
    return captured


@pytest.mark.asyncio
async def test_shared_prompt_turn_uses_session_bound_workspace(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    tmp_path, _ws_root, sessions_db = isolated_env
    _set_shared_turn_paths(tmp_path, monkeypatch)
    local_dir = tmp_path / "shared_local"
    local_dir.mkdir()
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace(
        "sess_local", {"kind": "local", "node": None, "root": str(local_dir)}
    )
    _register_linux_worker(monkeypatch)
    store.set_session_workspace(
        "sess_ssh", {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"}
    )
    fake_ssh = FakeSSHBackend("linux-worker", "/srv/app")
    monkeypatch.setattr(
        workspace_shared,
        "create_workspace_backend",
        lambda target, **_kwargs: fake_ssh
        if target.kind == "ssh"
        else LocalWorkspaceBackend(Path(target.root)),
    )
    captured = _patch_shared_turn_doubles(monkeypatch)

    from app.api.routes.agent_shared import AgentRunRequest
    from app.core import shared_turn
    from app.core.session_coordinator import TurnState

    ssh_turn = TurnState(
        session_id="sess_ssh", turn_id="turn-ssh", run_id="run-ssh", source="shared"
    )
    ssh_request = AgentRunRequest(
        prompt="pwd",
        session_id="sess_ssh",
        workspace_context="attached file context",
        worker="general",
    )
    outcome = await shared_turn.run_prompt_turn(ssh_turn, ssh_request)
    assert outcome is not None and outcome.event == "turn_complete"
    assert captured["backends"][-1] == (
        "sess_ssh",
        "ssh",
        "ssh://linux-worker:/srv/app",
    )
    ssh_context = captured["contexts"][-1]
    assert "Active Workspace: ssh://linux-worker:/srv/app" in ssh_context
    assert "SSH node: linux-worker" in ssh_context
    assert "quote this exact Active Workspace line" in ssh_context
    assert "do NOT wrap commands in `ssh`" in ssh_context
    assert "attached file context" in ssh_context

    local_turn = TurnState(
        session_id="sess_local", turn_id="turn-local", run_id="run-local", source="shared"
    )
    local_request = AgentRunRequest(
        prompt="pwd",
        session_id="sess_local",
        worker="general",
    )
    outcome = await shared_turn.run_prompt_turn(local_turn, local_request)
    assert outcome is not None and outcome.event == "turn_complete"
    assert captured["backends"][-1] == (
        "sess_local",
        "local",
        str(local_dir.resolve()),
    )
    assert f"local root: {local_dir.resolve()}" in captured["contexts"][-1]


@pytest.mark.asyncio
async def test_shared_approval_resume_keeps_session_bound_workspace(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    tmp_path, _ws_root, sessions_db = isolated_env
    _set_shared_turn_paths(tmp_path, monkeypatch)
    _register_linux_worker(monkeypatch)
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace(
        "sess_approval", {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"}
    )
    fake_ssh = FakeSSHBackend("linux-worker", "/srv/app")
    monkeypatch.setattr(
        workspace_shared,
        "create_workspace_backend",
        lambda target, **_kwargs: fake_ssh
        if target.kind == "ssh"
        else LocalWorkspaceBackend(Path(target.root)),
    )
    captured = _patch_shared_turn_doubles(monkeypatch)

    from app.core import shared_turn
    from app.core.session_coordinator import TurnState
    from app.security import PendingApproval, SQLiteApprovalStore

    approval_store = SQLiteApprovalStore()
    approval_store.save(
        PendingApproval(
            run_id="run_approval",
            session_id="sess_approval",
            system_prompt="sys",
            workspace_context="",
            model="dummy-model",
            max_steps=3,
            current_step=1,
            messages=[{"role": "user", "content": "pwd"}],
            pending_tool_calls=[],
            steps=[],
            worker="general",
        )
    )
    turn = TurnState(
        session_id="sess_approval",
        turn_id="turn-approval",
        run_id="run_approval",
        source="approval",
    )
    outcome = await shared_turn.run_approval_turn(
        turn, "run_approval", approved=True, reason=None
    )
    assert outcome is not None and outcome.event == "turn_complete"
    assert captured["backends"][-1] == (
        "sess_approval",
        "ssh",
        "ssh://linux-worker:/srv/app",
    )
    assert "Active Workspace: ssh://linux-worker:/srv/app" in captured["contexts"][-1]


def test_workspace_context_note_is_idempotent():
    backend = LocalWorkspaceBackend(Path("/tmp/ws"))
    first = workspace_shared.build_workspace_context_note(backend, "base context")
    second = workspace_shared.build_workspace_context_note(backend, first)
    assert second == first
    assert second.count("Active Workspace:") == 1


@pytest.mark.asyncio
async def test_ssh_tool_outputs_include_workspace_identity():
    from app.tools.builtin import ListDirTool, RunCommandTool

    from app.workspace import DirEntry

    backend = FakeSSHBackend(
        "termux",
        "/data/data/com.termux/files/home/projects",
        dirs={
            ".": [
                DirEntry(name="codetrans", is_dir=True),
                DirEntry(name="dice-dashboard", is_dir=True),
            ]
        },
    )
    list_out = await ListDirTool(workspace_backend=backend).run(".")
    assert "Workspace: ssh://termux:/data/data/com.termux/files/home/projects" in list_out
    assert "codetrans/" in list_out

    shell_out = await RunCommandTool(workspace_backend=backend).run("pwd")
    assert "Workspace: ssh://termux:/data/data/com.termux/files/home/projects" in shell_out
    assert "exit_code: 0" in shell_out


def test_active_workspace_endpoint_reports_session_backend(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    tmp_path, _ws_root, sessions_db = isolated_env
    local_dir = tmp_path / "local_proj"
    local_dir.mkdir()
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace(
        "sess-local", {"kind": "local", "node": None, "root": str(local_dir)}
    )
    _register_linux_worker(monkeypatch)
    store.set_session_workspace(
        "sess-ssh", {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"}
    )
    fake_ssh = FakeSSHBackend("linux-worker", "/srv/app")
    monkeypatch.setattr(
        workspace_shared,
        "create_workspace_backend",
        lambda target, **_kwargs: fake_ssh
        if target.kind == "ssh"
        else LocalWorkspaceBackend(Path(target.root)),
    )

    with TestClient(app) as client:
        res_local = client.get("/api/agent/workspace?session_id=sess-local")
        assert res_local.status_code == 200
        body = res_local.json()
        assert body["kind"] == "local"
        assert body["root"] == str(local_dir.resolve())
        assert body["source"] == "session-bound"

        res_ssh = client.get("/api/agent/workspace?session_id=sess-ssh")
        assert res_ssh.status_code == 200
        body = res_ssh.json()
        assert body["kind"] == "ssh"
        assert body["node"] == "linux-worker"
        assert body["display_uri"] == "ssh://linux-worker:/srv/app"
        assert body["source"] == "session-bound"
