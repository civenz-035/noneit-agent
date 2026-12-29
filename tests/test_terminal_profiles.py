"""Terminal profile discovery, launch plans and clean startup CWD tests."""
import asyncio
import base64
from types import SimpleNamespace
from typing import Any, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from app.workspace import NodeDescriptor, RemoteCapabilities, SSHConnectionPool
from app.workspace import terminal_profiles as tp
from app.workspace.ssh_pty import RemoteSSHPty

GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
MSYS_BASH = r"C:\msys64\usr\bin\bash.exe"
PWSH = r"C:\Program Files\PowerShell\7\pwsh.exe"


@pytest.fixture(autouse=True)
def _clean_cache():
    tp.clear_profile_cache()
    yield
    tp.clear_profile_cache()


def test_normalize_windows_cwd_forms():
    assert tp.normalize_windows_cwd("/C:/Work/demo") == r"C:\Work\demo"
    assert tp.normalize_windows_cwd("/c/Work/demo") == r"C:\Work\demo"
    assert tp.normalize_windows_cwd(r"C:\Work\demo") == r"C:\Work\demo"
    assert tp.normalize_windows_cwd("/C:/Work/My Projects") == r"C:\Work\My Projects"
    assert tp.normalize_windows_cwd("") == "C:\\"


def test_parse_probe_output_ignores_noise_and_duplicates():
    text = (
        "some banner\r\n"
        "PROFILE:pwsh=C:\\Program Files\\PowerShell\\7\\pwsh.exe\r\n"
        "PROFILE:PWSH=C:\\Other\\pwsh.exe\n"
        "PROFILE:git-bash=C:\\Program Files\\Git\\bin\\bash.exe\n"
        "  PROFILE:cmd=C:\\Windows\\System32\\cmd.exe  \n"
        "PROFILE:broken\nnot a profile line\n"
    )
    found = tp.parse_probe_output(text)
    assert found["pwsh"] == r"C:\Program Files\PowerShell\7\pwsh.exe"
    assert found["git-bash"] == GIT_BASH
    assert found["cmd"] == r"C:\Windows\System32\cmd.exe"
    assert "broken" not in found


def test_profile_discovery_orders_and_filters():
    found = {"cmd": r"C:\Windows\System32\cmd.exe", "git-bash": GIT_BASH, "pwsh": PWSH}
    profiles = tp.windows_profiles_from_probe(found)
    assert [item.id for item in profiles] == ["default", "pwsh", "cmd", "git-bash"]
    assert all(item.platform == "windows" for item in profiles)
    assert profiles[0].public() == {"id": "default", "label": "Default"}
    assert profiles[1].label == "PowerShell 7"
    assert profiles[3].path == GIT_BASH
    posix = tp.posix_profiles_from_probe({"sh": "/bin/sh", "fish": "/usr/bin/fish", "bash": "/bin/bash"})
    assert [item.id for item in posix] == ["default", "bash", "fish", "sh"]
    assert all(item.platform == "posix" for item in posix)


def test_build_local_launch_windows_arguments_and_env():
    profiles = tp.windows_profiles_from_probe(
        {"pwsh": PWSH, "powershell": r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
         "cmd": r"C:\Windows\System32\cmd.exe", "git-bash": GIT_BASH, "msys2": MSYS_BASH}
    )
    cwd = r"C:\Users\demo\My Projects"
    argv, env = tp.build_local_launch("pwsh", cwd, profiles, "windows")
    assert argv == [PWSH, "-NoLogo", "-WorkingDirectory", cwd] and env == {}
    argv, _env = tp.build_local_launch("powershell", cwd, profiles, "windows")
    assert argv[1:3] == ["-NoLogo", "-NoExit"] and argv[3] == "-Command"
    assert argv[4] == f"Set-Location -LiteralPath '{cwd}'"
    argv, _env = tp.build_local_launch("cmd", cwd, profiles, "windows")
    assert argv == [r"C:\Windows\System32\cmd.exe", "/d", "/k", "cd", "/d", cwd]
    argv, env = tp.build_local_launch("git-bash", cwd, profiles, "windows")
    assert argv == [GIT_BASH, "--login", "-i"] and env == {"CHERE_INVOKING": "1"}
    argv, env = tp.build_local_launch("msys2", cwd, profiles, "windows")
    assert argv == [MSYS_BASH, "--login", "-i"]
    assert env == {"CHERE_INVOKING": "1", "MSYSTEM": "UCRT64"}


def test_build_local_launch_posix_and_rejects_unknown_or_default():
    profiles = tp.posix_profiles_from_probe({"bash": "/usr/bin/bash", "zsh": "/usr/bin/zsh"})
    argv, env = tp.build_local_launch("bash", "/srv/demo", profiles, "posix")
    assert argv == ["/usr/bin/bash", "-l"] and env == {}
    for bad in ("default", "cmd", "unknown"):
        with pytest.raises(ValueError):
            tp.build_local_launch(bad, "/srv/demo", profiles, "posix")


def _decode_ps(command: str) -> str:
    prefix = "powershell.exe -NoProfile -NoLogo -EncodedCommand "
    assert command.startswith(prefix)
    return base64.b64decode(command[len(prefix):]).decode("utf-16-le")


def test_remote_windows_launch_quotes_spaces_and_sets_chere():
    profiles = tp.windows_profiles_from_probe(
        {"git-bash": GIT_BASH, "msys2": MSYS_BASH, "cmd": r"C:\Windows\System32\cmd.exe"}
    )
    root = "/C:/Work/My Projects"
    command, label, cwd = tp.build_remote_windows_launch("git-bash", root, profiles)
    assert label == "git-bash" and cwd == r"C:\Work\My Projects"
    script = _decode_ps(command)
    assert "Set-Location -LiteralPath 'C:\\Work\\My Projects'" in script
    assert "$env:CHERE_INVOKING='1'" in script
    assert f"& '{GIT_BASH}' --login -i" in script and MSYS_BASH not in script
    command, _label, _cwd = tp.build_remote_windows_launch("msys2", root, profiles)
    script = _decode_ps(command)
    assert "$env:MSYSTEM='UCRT64'" in script and f"& '{MSYS_BASH}' --login -i" in script
    assert tp.build_remote_windows_launch("default", root, profiles) is None
    with pytest.raises(ValueError):
        tp.build_remote_windows_launch("git-bash", root, [tp.TerminalProfile("default", "Default", "", "windows")])


def test_remote_posix_launch_quotes_path_and_default_is_none():
    profiles = tp.posix_profiles_from_probe({"bash": "/usr/bin/bash"})
    command, label, cwd = tp.build_remote_posix_launch("bash", "/srv/My Project", profiles)
    assert (label, cwd) == ("bash", "/srv/My Project")
    assert command == "cd '/srv/My Project' && exec /usr/bin/bash -l"
    assert tp.build_remote_posix_launch("default", "/srv/demo", profiles) is None


def test_windows_startup_bytes_cr_only_never_lf():
    payload = tp.windows_startup_bytes('cd "C:/Users/demo/My Projects"')
    assert payload == b'cd "C:/Users/demo/My Projects"\r'
    assert b"\n" not in payload


class _Reader:
    async def read(self, _n: int = 8192) -> bytes:
        return b""


class _Writer:
    def __init__(self) -> None:
        self.writes: List[bytes] = []

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    async def drain(self) -> None:
        return None


class _Proc:
    def __init__(self) -> None:
        self.stdout, self.stdin = _Reader(), _Writer()

    async def wait_closed(self) -> None:
        return None


class _Conn:
    def __init__(self) -> None:
        self.proc, self.commands = _Proc(), []

    async def create_process(self, command: Optional[str] = None, **_kw: Any) -> _Proc:
        self.commands.append(command)
        return self.proc


class _Pool(SSHConnectionPool):
    def __init__(self, conn: _Conn) -> None:
        super().__init__()
        self.conn = conn

    async def get(self, _node: NodeDescriptor) -> Tuple[Any, RemoteCapabilities]:
        return self.conn, RemoteCapabilities(home_dir="/C:/Users/demo", platform_kind="windows")


def test_remote_ssh_pty_profile_launches_directly_without_typed_cd():
    conn = _Conn()
    node = NodeDescriptor(node_id="win-demo", host="198.51.100.25", user="demo")
    profiles = tp.windows_profiles_from_probe({"git-bash": GIT_BASH})
    pty = RemoteSSHPty(node, "/C:/Work/demo", pool=_Pool(conn), profile_id="git-bash", profiles=profiles)
    asyncio.run(pty.start())
    assert conn.commands[0] is not None
    expected = (
        "Set-Location -LiteralPath 'C:\\Work\\demo'; "
        f"$env:CHERE_INVOKING='1'; & '{GIT_BASH}' --login -i"
    )
    assert _decode_ps(conn.commands[0]) == expected
    assert conn.proc.stdin.writes == []
    assert pty.shell_name == "git-bash" and pty.effective_cwd == r"C:\Work\demo"


def test_profiles_endpoint_returns_platform_active_and_public_list(monkeypatch):
    from app.config import get_settings
    from app.main import app
    import app.api.routes.workspace_terminal as route

    monkeypatch.setenv("ENABLE_TERMINAL", "true")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PAR_API_TOKEN", "")
    get_settings.cache_clear()
    profiles = tp.windows_profiles_from_probe({"git-bash": GIT_BASH})

    async def _profiles(*_args, **_kwargs):
        return profiles

    monkeypatch.setattr(route, "resolve_session_backend",
                        lambda **_kwargs: (SimpleNamespace(kind="local"), None, True))
    monkeypatch.setattr(route, "get_terminal_profiles", _profiles)
    try:
        response = TestClient(app).get("/api/agent/workspace/terminal/profiles")
        expected = {
            "platform": "windows", "active": "default",
            "profiles": [
                {"id": "default", "label": "Default"},
                {"id": "git-bash", "label": "Git Bash"},
            ],
        }
        assert response.status_code == 200 and response.json() == expected
    finally:
        get_settings.cache_clear()
