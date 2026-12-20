"""Unified file operations for both local and SSH workspace backends."""
import posixpath
import shutil
import stat as stat_mod
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Literal

if TYPE_CHECKING:
    from app.workspace.protocol import WorkspaceBackend

Kind = Literal["file", "dir"]


class FileOpError(Exception):
    """File operation error with HTTP status hint."""
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _resolve_and_check(backend: "WorkspaceBackend", rel_path: str, *, check_sensitive: bool = True) -> Any:
    from app.workspace.security import assert_not_sensitive
    rel_norm = (rel_path or ".").replace("\\", "/").strip()
    if not rel_norm or rel_norm == ".":
        raise FileOpError("Cannot operate on workspace root", status=400)
    if rel_norm.startswith("/") or ".." in rel_norm.split("/"):
        raise FileOpError(f"Path traversal not allowed: '{rel_path}'", status=400)
    if check_sensitive:
        try:
            assert_not_sensitive(rel_norm)
        except PermissionError as exc:
            raise FileOpError(str(exc), status=400) from exc
    return rel_norm


async def _exists(backend: "WorkspaceBackend", rel_path: str) -> bool:
    st = await backend.stat(rel_path)
    return st.exists


async def _is_dir(backend: "WorkspaceBackend", rel_path: str) -> bool:
    st = await backend.stat(rel_path)
    return st.is_dir


def _is_descendant(parent: str, child: str) -> bool:
    p = parent.replace("\\", "/").rstrip("/")
    c = child.replace("\\", "/").rstrip("/")
    return c == p or c.startswith(p + "/")


def _dedupe_name(name: str, existing: set) -> str:
    if name not in existing:
        return name
    dot_idx = name.rfind(".")
    base, ext = (name[:dot_idx], name[dot_idx:]) if dot_idx > 0 else (name, "")
    for i in range(1000):
        cand = f"{base} copy{ext}" if i == 0 else f"{base} copy {i}{ext}"
        if cand not in existing:
            return cand
    raise FileOpError(f"Could not find non-colliding name for '{name}'", status=409)


async def create_entry(backend: "WorkspaceBackend", rel_path: str, kind: Kind) -> Dict[str, Any]:
    """Create a new file or directory."""
    rel_norm = _resolve_and_check(backend, rel_path)
    if await _exists(backend, rel_norm):
        raise FileOpError(f"'{rel_norm}' already exists", status=409)
    if backend.kind == "local":
        target = Path(backend.root_path) / rel_norm
        if kind == "dir":
            target.mkdir(parents=True, exist_ok=False)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
    else:
        if kind == "dir":
            conn, caps = await backend._conn_and_caps()
            resolved = backend._resolve(rel_norm, caps)
            async with conn.start_sftp_client() as sftp:
                await backend._sftp_mkdirs(sftp, resolved)
        else:
            await backend.write_text(rel_norm, "", overwrite=False)
    return {"ok": True, "path": rel_norm, "type": kind}


async def move_entry(backend: "WorkspaceBackend", src: str, dst: str) -> Dict[str, Any]:
    """Move/rename a file or directory."""
    src_norm = _resolve_and_check(backend, src)
    dst_norm = _resolve_and_check(backend, dst)
    if not await _exists(backend, src_norm):
        raise FileOpError(f"Source '{src_norm}' not found", status=404)
    if await _exists(backend, dst_norm):
        raise FileOpError(f"Destination '{dst_norm}' already exists", status=409)
    if _is_descendant(src_norm, dst_norm):
        raise FileOpError(f"Cannot move '{src_norm}' into itself", status=400)
    if backend.kind == "local":
        src_path = Path(backend.root_path) / src_norm
        dst_path = Path(backend.root_path) / dst_norm
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_path), str(dst_path))
    else:
        conn, caps = await backend._conn_and_caps()
        src_resolved = backend._resolve(src_norm, caps)
        dst_resolved = backend._resolve(dst_norm, caps)
        async with conn.start_sftp_client() as sftp:
            dst_parent = posixpath.dirname(dst_resolved)
            if dst_parent:
                await backend._sftp_mkdirs(sftp, dst_parent)
            try:
                await sftp.rename(src_resolved, dst_resolved)
            except Exception:
                src_is_dir = await _is_dir(backend, src_norm)
                if src_is_dir:
                    await _ssh_copy_dir_recursive(backend, sftp, src_resolved, dst_resolved)
                    await _ssh_rmtree(sftp, src_resolved)
                else:
                    async with sftp.open(src_resolved, "rb") as rf:
                        data = await rf.read()
                    async with sftp.open(dst_resolved, "wb") as wf:
                        await wf.write(data)
                    await sftp.remove(src_resolved)
    return {"ok": True, "src": src_norm, "dst": dst_norm}


async def copy_entry(backend: "WorkspaceBackend", src: str, dst: str) -> Dict[str, Any]:
    """Copy a file or directory. Auto-dedupes if destination exists."""
    src_norm = _resolve_and_check(backend, src)
    dst_norm = _resolve_and_check(backend, dst)
    if not await _exists(backend, src_norm):
        raise FileOpError(f"Source '{src_norm}' not found", status=404)
    if _is_descendant(src_norm, dst_norm):
        raise FileOpError(f"Cannot copy '{src_norm}' into itself", status=400)
    if await _exists(backend, dst_norm):
        dst_parent = posixpath.dirname(dst_norm) or "."
        if backend.kind == "local":
            parent_path = Path(backend.root_path) / dst_parent
            existing = {e.name for e in parent_path.iterdir()} if parent_path.exists() else set()
        else:
            try:
                entries = await backend.list_dir(dst_parent, max_entries=500)
                existing = {e.name for e in entries}
            except Exception:
                existing = set()
        dst_name = posixpath.basename(dst_norm)
        new_name = _dedupe_name(dst_name, existing)
        dst_norm = posixpath.join(dst_parent, new_name) if dst_parent != "." else new_name
    if backend.kind == "local":
        src_path = Path(backend.root_path) / src_norm
        dst_path = Path(backend.root_path) / dst_norm
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        if src_path.is_dir():
            shutil.copytree(str(src_path), str(dst_path))
        else:
            shutil.copy2(str(src_path), str(dst_path))
    else:
        conn, caps = await backend._conn_and_caps()
        src_resolved = backend._resolve(src_norm, caps)
        dst_resolved = backend._resolve(dst_norm, caps)
        src_is_dir = await _is_dir(backend, src_norm)
        async with conn.start_sftp_client() as sftp:
            dst_parent = posixpath.dirname(dst_resolved)
            if dst_parent:
                await backend._sftp_mkdirs(sftp, dst_parent)
            if src_is_dir:
                await _ssh_copy_dir_recursive(backend, sftp, src_resolved, dst_resolved)
            else:
                async with sftp.open(src_resolved, "rb") as rf:
                    data = await rf.read()
                async with sftp.open(dst_resolved, "wb") as wf:
                    await wf.write(data)
    return {"ok": True, "src": src_norm, "dst": dst_norm}


async def delete_entry(backend: "WorkspaceBackend", rel_path: str, recursive: bool = False) -> Dict[str, Any]:
    """Delete a file or directory. Requires recursive=True for non-empty dirs."""
    rel_norm = _resolve_and_check(backend, rel_path)
    if not rel_norm or rel_norm == ".":
        raise FileOpError("Cannot delete workspace root", status=400)
    if not await _exists(backend, rel_norm):
        raise FileOpError(f"'{rel_norm}' not found", status=404)
    is_dir = await _is_dir(backend, rel_norm)
    if backend.kind == "local":
        target = Path(backend.root_path) / rel_norm
        if is_dir:
            if not recursive and any(True for _ in target.iterdir()):
                raise FileOpError(f"Directory '{rel_norm}' is not empty. Use recursive=True.", status=400)
            shutil.rmtree(str(target))
        else:
            target.unlink()
    else:
        conn, caps = await backend._conn_and_caps()
        resolved = backend._resolve(rel_norm, caps)
        async with conn.start_sftp_client() as sftp:
            if is_dir:
                if not recursive:
                    try:
                        if await sftp.readdir(resolved):
                            raise FileOpError(f"Directory '{rel_norm}' is not empty. Use recursive=True.", status=400)
                    except FileOpError:
                        raise
                    except Exception:
                        pass
                await _ssh_rmtree(sftp, resolved)
            else:
                await sftp.remove(resolved)
    return {"ok": True, "path": rel_norm}


# -------------------- SSH helpers --------------------

async def _ssh_copy_dir_recursive(backend: "WorkspaceBackend", sftp: Any, src_dir: str, dst_dir: str) -> None:
    try:
        await sftp.mkdir(dst_dir)
    except Exception:
        pass
    for entry in await sftp.readdir(src_dir):
        name = getattr(entry, "filename", "")
        if not name or name in {".", ".."}:
            continue
        src_child, dst_child = posixpath.join(src_dir, name), posixpath.join(dst_dir, name)
        attrs = getattr(entry, "attrs", None)
        mode = getattr(attrs, "permissions", None) or 0
        if stat_mod.S_ISDIR(mode) if mode else False:
            await _ssh_copy_dir_recursive(backend, sftp, src_child, dst_child)
        else:
            async with sftp.open(src_child, "rb") as rf:
                data = await rf.read()
            async with sftp.open(dst_child, "wb") as wf:
                await wf.write(data)


async def _ssh_rmtree(sftp: Any, remote_dir: str) -> None:
    try:
        entries = await sftp.readdir(remote_dir)
    except Exception:
        entries = []
    for entry in entries:
        name = getattr(entry, "filename", "")
        if not name or name in {".", ".."}:
            continue
        child = posixpath.join(remote_dir, name)
        attrs = getattr(entry, "attrs", None)
        mode = getattr(attrs, "permissions", None) or 0
        if stat_mod.S_ISDIR(mode) if mode else False:
            await _ssh_rmtree(sftp, child)
        else:
            await sftp.remove(child)
    await sftp.rmdir(remote_dir)


__all__ = ["FileOpError", "copy_entry", "create_entry", "delete_entry", "move_entry"]
