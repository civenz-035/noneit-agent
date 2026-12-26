"""Phase 2 tests: session-scoped workspace binding, node mesh APIs, and agent isolation."""
from pathlib import Path
from typing import Dict, List, Optional

from fastapi.testclient import TestClient
import pytest

from app.api.routes import agent as agent_facade
from app.api.routes import agent_run, agent_sessions, workspace, workspace_nodes, workspace_shared
from app.config import get_settings
from app.main import app
from app.memory import SQLiteSessionStore
from app.workspace import (
    CommandResult,
    DirEntry,
    FileStat,
    LocalWorkspaceBackend,
    NodeDescriptor,
    QuickBookmark,
    WorkspaceTarget,
    close_shared_ssh_pool,
    get_shared_ssh_pool,
)


class FakeSSHBackend:
    """In-memory mock implementing the ``WorkspaceBackend`` protocol for tests."""

    def __init__(
        self,
        node_id: str,
        root_path: str,
        *,
        dirs: Optional[Dict[str, List[DirEntry]]] = None,
        files: Optional[Dict[str, bytes]] = None,
        bookmarks: Optional[List[QuickBookmark]] = None,
        reachable: bool = True,
    ) -> None:
        self._node_id = node_id
        self._root_path = root_path
        self._dirs = dirs or {
            ".": [DirEntry(name="src", is_dir=True), DirEntry(name="README.md", is_dir=False, size=12)]
        }
        self._files = files or {"README.md": b"hello remote"}
        self._bookmarks = bookmarks or [
            QuickBookmark(label="Home", path="/home/tester"),
            QuickBookmark(label="Projects", path="/srv/app"),
        ]
        self._reachable = reachable

    @property
    def kind(self) -> str:
        return "ssh"

    @property
    def node_id(self) -> Optional[str]:
        return self._node_id

    @property
    def root_path(self) -> str:
        return self._root_path

    @property
    def display_uri(self) -> str:
        return f"ssh://{self._node_id}:{self._root_path}"

    async def list_bookmarks(self) -> List[QuickBookmark]:
        if not self._reachable:
            raise ConnectionError("host unreachable")
        return list(self._bookmarks)

    async def stat(self, path: str) -> FileStat:
        if not self._reachable:
            raise ConnectionError("host unreachable")
        if path in (".", "") or path in self._dirs:
            return FileStat(exists=True, is_dir=True, is_file=False, size=0, mtime=100.0)
        if path in self._files:
            return FileStat(
                exists=True,
                is_dir=False,
                is_file=True,
                size=len(self._files[path]),
                mtime=200.0,
            )
        return FileStat(exists=False)

    async def is_dir(self, path: str) -> bool:
        st = await self.stat(path)
        return st.exists and st.is_dir

    async def list_dir(self, path: str = ".", max_entries: int = 100) -> List[DirEntry]:
        if not self._reachable:
            raise ConnectionError("host unreachable")
        return list(self._dirs.get(path, []))[:max_entries]

    async def read_text(self, path: str) -> str:
        return (await self.read_bytes(path)).decode("utf-8")

    async def write_text(self, path: str, content: str, *, overwrite: bool = False) -> None:
        await self.write_bytes(path, content.encode("utf-8"))

    async def read_bytes(self, path: str) -> bytes:
        if not self._reachable:
            raise ConnectionError("host unreachable")
        if path not in self._files:
            raise FileNotFoundError(path)
        return self._files[path]

    async def write_bytes(self, path: str, content: bytes) -> None:
        if not self._reachable:
            raise ConnectionError("host unreachable")
        self._files[path] = content

    async def search_text(self, pattern: str, path: str = ".", max_matches: int = 50) -> List[str]:
        return []

    async def run_command(self, command: str, cwd: Optional[str] = None, timeout_sec: int = 30) -> CommandResult:
        return CommandResult(exit_code=0, stdout=f"ran on {self._node_id}: {command}", stderr="")

    async def resolve_display_path(self, rel_path: str = ".") -> str:
        """Resolve a relative path to an absolute remote path (mock implementation)."""
        if rel_path in (".", ""):
            return self._root_path
        if rel_path == "~":
            return f"/home/{self._node_id}"
        if rel_path.startswith("~/"):
            return f"/home/{self._node_id}/{rel_path[2:]}"
        # For absolute paths, return as-is
        if rel_path.startswith("/"):
            return rel_path
        # For relative paths, join to root
        import posixpath
        return posixpath.join(self._root_path.rstrip("/"), rel_path)


def _sample_nodes() -> List[NodeDescriptor]:
    return [
        NodeDescriptor(
            node_id="linux-worker",
            host="198.51.100.10",
            port=22,
            user="dev",
            platform="posix",
            role="worker",
            aliases=("worker",),
        ),
        NodeDescriptor(
            node_id="mobile-edge",
            host="198.51.100.20",
            port=8022,
            user="edge",
            platform="android",
            role="mobile",
        ),
    ]


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sessions_db = tmp_path / "sessions.db"
    ws_root = tmp_path / "default_ws"
    ws_root.mkdir()
    (ws_root / "local_default.txt").write_text("default local", encoding="utf-8")
    monkeypatch.setenv("SESSIONS_DB_PATH", str(sessions_db))
    monkeypatch.setenv("WORKSPACE_ROOT", str(ws_root))
    monkeypatch.setenv("NONEIT_WORKSPACE_ROOT", str(ws_root))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("PAR_API_TOKEN", raising=False)
    get_settings.cache_clear()
    yield tmp_path, ws_root, sessions_db
    get_settings.cache_clear()


def test_store_workspace_persistence_and_cleanup(isolated_env):
    _tmp_path, _ws_root, sessions_db = isolated_env
    store = SQLiteSessionStore(sessions_db)

    # Works on a brand-new session before any chat messages exist.
    store.set_session_workspace(
        "sess-new",
        {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"},
    )
    bound = store.get_session_workspace("sess-new")
    assert bound == {
        "kind": "ssh",
        "node": "linux-worker",
        "root": "/srv/app",
        "display_uri": "ssh://linux-worker:/srv/app",
    }

    sessions = store.list_sessions()
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "sess-new"
    assert sessions[0]["message_count"] == 0
    assert sessions[0]["workspace"] == bound

    # Resetting clears only the workspace binding, leaving the session row.
    store.delete_session_workspace("sess-new")
    assert store.get_session_workspace("sess-new") is None
    assert store.session_exists("sess-new") is True

    # Re-bind and delete session -> settings cleaned up.
    store.set_session_workspace(
        "sess-new",
        {"kind": "local", "node": None, "root": "/tmp/project"},
    )
    assert store.clear_session("sess-new") is True
    assert store.get_session_workspace("sess-new") is None


def test_session_workspace_api_local_and_ssh(isolated_env, monkeypatch: pytest.MonkeyPatch):
    tmp_path, ws_root, _sessions_db = isolated_env
    project_dir = tmp_path / "my_project"
    project_dir.mkdir()

    ssh_backends = {
        ("linux-worker", "/srv/app"): FakeSSHBackend("linux-worker", "/srv/app", reachable=True),
        ("win-workstation", "C:/dead"): FakeSSHBackend("win-workstation", "C:/dead", reachable=False),
    }

    def _fake_create(target, **_kwargs):
        if isinstance(target, WorkspaceTarget) and target.kind == "ssh":
            key = (target.node, target.root)
            return ssh_backends.get(key, FakeSSHBackend(target.node or "unknown", target.root, reachable=False))
        return LocalWorkspaceBackend(Path(target.root))

    monkeypatch.setattr(agent_sessions, "create_workspace_backend", _fake_create)

    with TestClient(app) as client:
        # Default fallback before binding.
        res = client.get("/api/agent/sessions/s1/workspace")
        assert res.status_code == 200
        body = res.json()
        assert body["workspace"] is None
        assert body["effective"]["is_default"] is True
        assert body["effective"]["root"] == str(ws_root.resolve())

        # Local non-existent path -> 400
        res_bad = client.put(
            "/api/agent/sessions/s1/workspace",
            json={"kind": "local", "root": str(tmp_path / "does_not_exist"), "verify": True},
        )
        assert res_bad.status_code == 400

        # Sensitive path (.env) -> 400
        res_env = client.put(
            "/api/agent/sessions/s1/workspace",
            json={"kind": "local", "root": str(tmp_path / ".env"), "verify": False},
        )
        assert res_env.status_code == 400

        # Valid local binding
        res_ok = client.put(
            "/api/agent/sessions/s1/workspace",
            json={"kind": "local", "root": str(project_dir), "verify": True},
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["workspace"]["root"] == str(project_dir)

        # Remote SSH valid binding
        res_ssh = client.put(
            "/api/agent/sessions/s2/workspace",
            json={"kind": "ssh", "node": "linux-worker", "root": "/srv/app", "verify": True},
        )
        assert res_ssh.status_code == 200
        assert res_ssh.json()["display_uri"] == "ssh://linux-worker:/srv/app"

        # Remote SSH unreachable -> 502
        res_unreach = client.put(
            "/api/agent/sessions/s3/workspace",
            json={"kind": "ssh", "node": "win-workstation", "root": "C:/dead", "verify": True},
        )
        assert res_unreach.status_code == 502

        # GET /agent/sessions/{id} includes workspace metadata
        res_hist = client.get("/api/agent/sessions/s2")
        assert res_hist.status_code == 200
        assert res_hist.json()["workspace"]["node"] == "linux-worker"

        # DELETE resets back to global default
        res_del = client.delete("/api/agent/sessions/s2/workspace")
        assert res_del.status_code == 200
        assert res_del.json()["reset"] is True
        assert res_del.json()["effective"]["is_default"] is True


def _register_linux_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend linux-worker.node.env exists so session-bound SSH resolves."""
    from app.workspace.node_mesh import NodeDescriptor

    def _resolve(self, node_name: str):
        if node_name == "linux-worker":
            return NodeDescriptor(node_id="linux-worker", host="198.51.100.10", user="dev")
        return None

    monkeypatch.setattr(workspace_shared.NodeMeshResolver, "resolve", _resolve)


def test_nodes_bookmarks_browse_tree_and_file_apis(isolated_env, monkeypatch: pytest.MonkeyPatch):
    _tmp_path, ws_root, sessions_db = isolated_env
    _register_linux_worker(monkeypatch)
    store = SQLiteSessionStore(sessions_db)
    store.set_session_workspace(
        "sess-remote",
        {"kind": "ssh", "node": "linux-worker", "root": "/srv/app"},
    )

    monkeypatch.setattr(
        workspace_nodes.NodeMeshResolver,
        "list_nodes",
        lambda self: _sample_nodes(),
    )

    async def _fake_probe(host: str, port: int, timeout: float = 1.5) -> bool:
        return host == "198.51.100.10"

    monkeypatch.setattr(workspace_nodes, "_tcp_probe", _fake_probe)

    fake_linux = FakeSSHBackend(
        "linux-worker",
        "/srv/app",
        dirs={".": [DirEntry(name="app", is_dir=True), DirEntry(name="README.md", is_dir=False, size=12)]},
        files={"README.md": b"hello remote"},
    )
    fake_mobile = FakeSSHBackend(
        "mobile-edge",
        "/data/data/com.termux/files/home",
        bookmarks=[QuickBookmark(label="Home", path="/data/data/com.termux/files/home"), QuickBookmark(label="Storage", path="/sdcard")],
    )

    def _fake_create_backend(target, **_kwargs):
        if isinstance(target, WorkspaceTarget) and target.kind == "ssh":
            if target.node == "mobile-edge":
                return fake_mobile
            return fake_linux
        return FakeSSHBackend("local", str(ws_root))

    monkeypatch.setattr(workspace_shared, "create_workspace_backend", _fake_create_backend)

    with TestClient(app) as client:
        # /nodes without probe
        res_nodes = client.get("/api/agent/workspace/nodes")
        assert res_nodes.status_code == 200
        ids = [n["id"] for n in res_nodes.json()["nodes"]]
        assert ids == ["local", "linux-worker", "mobile-edge"]
        assert "reachable" not in res_nodes.json()["nodes"][0]

        # /nodes with probe=true
        res_probe = client.get("/api/agent/workspace/nodes?probe=true")
        assert res_probe.status_code == 200
        by_id = {n["id"]: n for n in res_probe.json()["nodes"]}
        assert by_id["local"]["reachable"] is True
        assert by_id["linux-worker"]["reachable"] is True
        assert by_id["mobile-edge"]["reachable"] is False

        # /bookmarks for mobile-edge
        res_bm = client.get("/api/agent/workspace/bookmarks?target=ssh:mobile-edge")
        assert res_bm.status_code == 200
        labels = [b["label"] for b in res_bm.json()["bookmarks"]]
        assert labels == ["Home", "Storage"]

        # /browse ad-hoc SSH target
        res_browse = client.get("/api/agent/workspace/browse?target=ssh:linux-worker&path=/srv")
        assert res_browse.status_code == 200
        assert res_browse.json()["path"] == "/srv/app"
        assert res_browse.json()["parent"] == "/srv"
        assert [e["name"] for e in res_browse.json()["entries"]] == ["app", "README.md"]

        # /tree bound to session
        res_tree = client.get("/api/agent/workspace/tree?session_id=sess-remote")
        assert res_tree.status_code == 200
        assert res_tree.json()["root"] == "ssh://linux-worker:/srv/app"

        # /file GET & PUT bound to session
        res_file = client.get("/api/agent/workspace/file?session_id=sess-remote&path=README.md")
        assert res_file.status_code == 200
        assert res_file.json()["content"] == "hello remote"

        res_put = client.put(
            "/api/agent/workspace/file",
            json={
                "session_id": "sess-remote",
                "path": "README.md",
                "content": "updated remote",
                "expected_mtime": 200.0,
            },
        )
        assert res_put.status_code == 200
        assert fake_linux._files["README.md"] == b"updated remote"

        # Backward compatibility: default /tree and /file still use local ws_root
        res_default_tree = client.get("/api/agent/workspace/tree")
        assert res_default_tree.status_code == 200
        assert any(e["name"] == "local_default.txt" for e in res_default_tree.json()["entries"])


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
