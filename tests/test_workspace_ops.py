"""Unit tests for file operations (create, move, copy, delete) on local and SSH workspaces."""
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# -------------------- Fixtures --------------------


@pytest.fixture
def temp_workspace():
    """Create a temporary workspace directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def local_backend(temp_workspace):
    """Create a local workspace backend."""
    # Import here to avoid circular import at module load
    from app.workspace.local_backend import LocalWorkspaceBackend
    return LocalWorkspaceBackend(temp_workspace)


# -------------------- Local Backend Tests --------------------


@pytest.mark.asyncio
async def test_create_file(local_backend, temp_workspace):
    """Create a new file in local workspace."""
    from app.workspace.file_ops import create_entry
    result = await create_entry(local_backend, "new_file.txt", "file")
    assert result["ok"] is True
    assert result["path"] == "new_file.txt"
    assert result["type"] == "file"
    assert (temp_workspace / "new_file.txt").exists()


@pytest.mark.asyncio
async def test_create_dir(local_backend, temp_workspace):
    """Create a new directory in local workspace."""
    from app.workspace.file_ops import create_entry
    result = await create_entry(local_backend, "new_folder", "dir")
    assert result["ok"] is True
    assert result["path"] == "new_folder"
    assert result["type"] == "dir"
    assert (temp_workspace / "new_folder").is_dir()


@pytest.mark.asyncio
async def test_create_nested_dir(local_backend, temp_workspace):
    """Create nested directories with parents."""
    from app.workspace.file_ops import create_entry
    result = await create_entry(local_backend, "a/b/c", "dir")
    assert result["ok"] is True
    assert (temp_workspace / "a/b/c").is_dir()


@pytest.mark.asyncio
async def test_create_already_exists(local_backend, temp_workspace):
    """Reject creating a file that already exists (409)."""
    from app.workspace.file_ops import create_entry, FileOpError
    (temp_workspace / "exists.txt").touch()
    with pytest.raises(FileOpError) as exc_info:
        await create_entry(local_backend, "exists.txt", "file")
    assert exc_info.value.status == 409


@pytest.mark.asyncio
async def test_move_file(local_backend, temp_workspace):
    """Rename/move a file."""
    from app.workspace.file_ops import move_entry
    (temp_workspace / "old.txt").write_text("content")
    result = await move_entry(local_backend, "old.txt", "new.txt")
    assert result["ok"] is True
    assert not (temp_workspace / "old.txt").exists()
    assert (temp_workspace / "new.txt").read_text() == "content"


@pytest.mark.asyncio
async def test_move_dir(local_backend, temp_workspace):
    """Rename/move a directory."""
    from app.workspace.file_ops import move_entry
    (temp_workspace / "olddir").mkdir()
    (temp_workspace / "olddir/file.txt").write_text("data")
    result = await move_entry(local_backend, "olddir", "newdir")
    assert result["ok"] is True
    assert not (temp_workspace / "olddir").exists()
    assert (temp_workspace / "newdir/file.txt").read_text() == "data"


@pytest.mark.asyncio
async def test_move_nonexistent(local_backend):
    """Reject moving a nonexistent source (404)."""
    from app.workspace.file_ops import move_entry, FileOpError
    with pytest.raises(FileOpError) as exc_info:
        await move_entry(local_backend, "missing.txt", "dst.txt")
    assert exc_info.value.status == 404


@pytest.mark.asyncio
async def test_move_into_self(local_backend, temp_workspace):
    """Reject moving a directory into itself (400)."""
    from app.workspace.file_ops import move_entry, FileOpError
    (temp_workspace / "folder").mkdir()
    with pytest.raises(FileOpError) as exc_info:
        await move_entry(local_backend, "folder", "folder/sub")
    assert exc_info.value.status == 400


@pytest.mark.asyncio
async def test_copy_file(local_backend, temp_workspace):
    """Copy a file."""
    from app.workspace.file_ops import copy_entry
    (temp_workspace / "src.txt").write_text("copy me")
    result = await copy_entry(local_backend, "src.txt", "dst.txt")
    assert result["ok"] is True
    assert (temp_workspace / "src.txt").exists()  # Original stays
    assert (temp_workspace / "dst.txt").read_text() == "copy me"


@pytest.mark.asyncio
async def test_copy_dir(local_backend, temp_workspace):
    """Copy a directory recursively."""
    from app.workspace.file_ops import copy_entry
    (temp_workspace / "srcdir").mkdir()
    (temp_workspace / "srcdir/a.txt").write_text("a")
    (temp_workspace / "srcdir/sub").mkdir()
    (temp_workspace / "srcdir/sub/b.txt").write_text("b")

    result = await copy_entry(local_backend, "srcdir", "dstdir")
    assert result["ok"] is True
    assert (temp_workspace / "srcdir").exists()  # Original stays
    assert (temp_workspace / "dstdir/a.txt").read_text() == "a"
    assert (temp_workspace / "dstdir/sub/b.txt").read_text() == "b"


@pytest.mark.asyncio
async def test_copy_into_self(local_backend, temp_workspace):
    """Reject copying a directory into itself (400)."""
    from app.workspace.file_ops import copy_entry, FileOpError
    (temp_workspace / "folder").mkdir()
    with pytest.raises(FileOpError) as exc_info:
        await copy_entry(local_backend, "folder", "folder/copy")
    assert exc_info.value.status == 400


@pytest.mark.asyncio
async def test_delete_file(local_backend, temp_workspace):
    """Delete a file."""
    from app.workspace.file_ops import delete_entry
    (temp_workspace / "todelete.txt").write_text("bye")
    result = await delete_entry(local_backend, "todelete.txt")
    assert result["ok"] is True
    assert not (temp_workspace / "todelete.txt").exists()


@pytest.mark.asyncio
async def test_delete_empty_dir(local_backend, temp_workspace):
    """Delete an empty directory."""
    from app.workspace.file_ops import delete_entry
    (temp_workspace / "emptydir").mkdir()
    result = await delete_entry(local_backend, "emptydir", recursive=False)
    assert result["ok"] is True
    assert not (temp_workspace / "emptydir").exists()


@pytest.mark.asyncio
async def test_delete_nonempty_dir_requires_recursive(local_backend, temp_workspace):
    """Reject deleting non-empty dir without recursive=True (400)."""
    from app.workspace.file_ops import delete_entry, FileOpError
    (temp_workspace / "dir").mkdir()
    (temp_workspace / "dir/file.txt").write_text("data")
    with pytest.raises(FileOpError) as exc_info:
        await delete_entry(local_backend, "dir", recursive=False)
    assert exc_info.value.status == 400


@pytest.mark.asyncio
async def test_delete_dir_recursive(local_backend, temp_workspace):
    """Delete a directory recursively."""
    from app.workspace.file_ops import delete_entry
    (temp_workspace / "dir").mkdir()
    (temp_workspace / "dir/file.txt").write_text("data")
    (temp_workspace / "dir/sub").mkdir()
    (temp_workspace / "dir/sub/nested.txt").write_text("nested")

    result = await delete_entry(local_backend, "dir", recursive=True)
    assert result["ok"] is True
    assert not (temp_workspace / "dir").exists()


@pytest.mark.asyncio
async def test_delete_workspace_root_rejected(local_backend):
    """Reject deleting workspace root (400)."""
    from app.workspace.file_ops import delete_entry, FileOpError
    with pytest.raises(FileOpError) as exc_info:
        await delete_entry(local_backend, ".")
    assert exc_info.value.status == 400


# -------------------- Security Tests --------------------


@pytest.mark.asyncio
async def test_traversal_rejected(local_backend):
    """Reject path traversal attempts (400)."""
    from app.workspace.file_ops import create_entry, FileOpError
    with pytest.raises(FileOpError) as exc_info:
        await create_entry(local_backend, "../outside.txt", "file")
    assert exc_info.value.status == 400

    with pytest.raises(FileOpError) as exc_info:
        await create_entry(local_backend, "sub/../../outside.txt", "file")
    assert exc_info.value.status == 400


@pytest.mark.asyncio
async def test_sensitive_file_rejected(local_backend):
    """Reject operations on sensitive files like .env (400)."""
    from app.workspace.file_ops import create_entry, FileOpError
    with pytest.raises(FileOpError) as exc_info:
        await create_entry(local_backend, ".env", "file")
    assert exc_info.value.status == 400

    with pytest.raises(FileOpError) as exc_info:
        await create_entry(local_backend, "secrets.key", "file")
    assert exc_info.value.status == 400


# -------------------- SSH Backend Mock Tests --------------------


@pytest.mark.asyncio
async def test_ssh_create_file():
    """SSH backend create_file delegates to write_text."""
    from app.workspace.file_ops import create_entry
    mock_backend = MagicMock()
    mock_backend.kind = "ssh"
    mock_backend.stat = AsyncMock(return_value=MagicMock(exists=False))
    mock_backend.write_text = AsyncMock()
    mock_backend._resolve = MagicMock(return_value="/home/user/test.txt")
    mock_backend._conn_and_caps = AsyncMock(return_value=(MagicMock(), MagicMock()))

    result = await create_entry(mock_backend, "test.txt", "file")
    assert result["ok"] is True
    mock_backend.write_text.assert_called_once_with("test.txt", "", overwrite=False)


@pytest.mark.asyncio
async def test_ssh_delete_file():
    """SSH backend delete_file uses SFTP remove."""
    from app.workspace.file_ops import delete_entry
    mock_sftp = AsyncMock()
    mock_conn = MagicMock()
    mock_conn.start_sftp_client = MagicMock(return_value=AsyncMock())
    mock_conn.start_sftp_client.return_value.__aenter__ = AsyncMock(return_value=mock_sftp)
    mock_conn.start_sftp_client.return_value.__aexit__ = AsyncMock()

    mock_caps = MagicMock()
    mock_caps.platform_kind = "posix"

    mock_backend = MagicMock()
    mock_backend.kind = "ssh"
    mock_backend.stat = AsyncMock(return_value=MagicMock(exists=True, is_dir=False, is_file=True))
    mock_backend._conn_and_caps = AsyncMock(return_value=(mock_conn, mock_caps))
    mock_backend._resolve = MagicMock(return_value="/home/user/test.txt")

    result = await delete_entry(mock_backend, "test.txt")
    assert result["ok"] is True
    mock_sftp.remove.assert_called_once_with("/home/user/test.txt")


# -------------------- Line Count Verification --------------------


def test_file_ops_line_count():
    """Verify file_ops.py is under 350 lines."""
    file_path = Path(__file__).parent.parent / "app" / "workspace" / "file_ops.py"
    lines = len(file_path.read_text().splitlines())
    assert lines < 350, f"file_ops.py has {lines} lines, should be < 350"


def test_workspace_ops_line_count():
    """Verify workspace_ops.py is under 250 lines."""
    file_path = Path(__file__).parent.parent / "app" / "api" / "routes" / "workspace_ops.py"
    lines = len(file_path.read_text().splitlines())
    assert lines < 250, f"workspace_ops.py has {lines} lines, should be < 250"
