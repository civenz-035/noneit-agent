"""Windows terminal backend tests: ConPTY selection, env block and roundtrip."""
import asyncio
import sys

import pytest

from app.workspace import windows_conpty
from app.workspace.windows_conpty import build_environment_block


def test_environment_block_is_sorted_utf16_and_skips_bad_keys():
    block = build_environment_block(
        {"B": "2", "a": "1", "bad=key": "ignored", "EMPTY": ""}
    )
    raw = bytes(block)
    expected = "a=1\0B=2\0EMPTY=\0\0".encode("utf-16-le")
    assert raw == expected


def test_conpty_supported_is_false_off_windows():
    if sys.platform != "win32":
        assert windows_conpty.conpty_supported() is False
    else:
        assert isinstance(windows_conpty.conpty_supported(), bool)


def test_spawn_shell_prefers_native_conpty(monkeypatch, tmp_path):
    import app.api.routes.workspace_terminal as route

    sentinel = object()
    seen = {}

    def fake_conpty(cwd, argv, env_extra):
        seen["cwd"] = cwd
        seen["argv"] = argv
        seen["env"] = env_extra
        return sentinel

    monkeypatch.setattr(route, "_IS_WINDOWS", True)
    monkeypatch.setattr(route, "WindowsConpty", fake_conpty)
    argv = [r"C:\Program Files\Git\bin\bash.exe", "--login", "-i"]
    shell = asyncio.run(route._spawn_shell(tmp_path, argv, {"CHERE_INVOKING": "1"}))
    assert shell is sentinel
    assert seen == {"cwd": tmp_path, "argv": argv, "env": {"CHERE_INVOKING": "1"}}


def test_spawn_shell_falls_back_to_pipes_without_conpty_or_winpty(monkeypatch, tmp_path):
    import app.api.routes.workspace_terminal as route

    def broken_conpty(*_args, **_kwargs):
        raise OSError("ConPTY unavailable")

    class FakePipes:
        def __init__(self, cwd, argv, env_extra):
            self.cwd = cwd
            self.argv = argv
            self.env_extra = env_extra
            self.started = False

        async def start(self):
            self.started = True

    monkeypatch.setattr(route, "_IS_WINDOWS", True)
    monkeypatch.setattr(route, "WindowsConpty", broken_conpty)
    monkeypatch.setattr(route, "WindowsPipes", FakePipes)
    monkeypatch.setitem(sys.modules, "winpty", None)
    shell = asyncio.run(route._spawn_shell(tmp_path, ["cmd.exe", "/Q"], {"X": "1"}))
    assert isinstance(shell, FakePipes) and shell.started is True
    assert shell.argv == ["cmd.exe", "/Q"] and shell.env_extra == {"X": "1"}


@pytest.mark.skipif(sys.platform != "win32", reason="ConPTY is Windows-only")
def test_conpty_cmd_roundtrip_when_supported():
    if not windows_conpty.conpty_supported():
        pytest.skip("ConPTY not available on this Windows build")
    cmd = windows_conpty._ConptyProcess(
        [r"C:\Windows\System32\cmd.exe", "/Q", "/C", "echo HELLO_CONPTY"],
        str(__import__("pathlib").Path.cwd()),
        {"PATH": __import__("os").environ.get("PATH", "")},
    )
    chunks = []
    try:
        while True:
            chunk = cmd.read()
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        cmd.close()
    text = b"".join(chunks).decode("utf-8", errors="replace")
    assert "HELLO_CONPTY" in text
    assert cmd.poll() == 0
