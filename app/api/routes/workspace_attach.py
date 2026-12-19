"""Attach workspace files/folders and dropped uploads as chat context.

Folder and upload attachments are bounded collections of text files. They are
read into the request payload only and never written into WORKSPACE_ROOT.
"""
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.api.routes.workspace import MAX_ATTACH_BYTES, _looks_binary, _root_and_candidate
from app.security import Role, require_auth

router = APIRouter()

MAX_FOLDER_FILES = 30
MAX_FOLDER_TOTAL_BYTES = 24_000
MAX_FOLDER_DEPTH = 8
MAX_SKIPPED_ENTRIES = 50

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".next",
    "dist",
    "build",
    ".tmp",
}
SECRET_NAMES = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keystore", ".jks")


def _secret_name(name: str) -> bool:
    lower = name.lower()
    return (
        lower == ".env"
        or lower.startswith(".env.")
        or lower in SECRET_NAMES
        or lower.endswith(SECRET_SUFFIXES)
    )


def _secret_label(label: str) -> bool:
    return any(_secret_name(part) for part in label.split("/") if part)


def _skip(skipped: List[Dict[str, str]], path: str, reason: str) -> None:
    if len(skipped) < MAX_SKIPPED_ENTRIES:
        skipped.append({"path": path, "reason": reason})


def _read_text(path: Path, allow: int) -> tuple:
    """Return (content, size, truncated, binary) reading at most allow + 1 bytes."""
    with path.open("rb") as handle:
        sample = handle.read(allow + 1)
    size = path.stat().st_size
    binary = _looks_binary(sample[: min(len(sample), MAX_ATTACH_BYTES)])
    if binary:
        return "", size, False, True
    truncated = len(sample) > allow
    content = sample[:allow].decode("utf-8", errors="replace")
    return content, size, truncated, False


def _file_entry(path: Path, label: str) -> Dict[str, Any]:
    content, size, truncated, binary = _read_text(path, MAX_ATTACH_BYTES)
    if binary:
        raise HTTPException(status_code=400, detail="binary files cannot be attached")
    return {
        "kind": "file",
        "path": label,
        "size": size,
        "truncated": truncated,
        "content": content,
    }


def _folder_entries(folder: Path, root: Path) -> Dict[str, Any]:
    rel_root = folder.relative_to(root).as_posix()
    if rel_root == ".":
        rel_root = ""
    files: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    remaining = MAX_FOLDER_TOTAL_BYTES
    skipped_count = 0
    discovered = 0
    any_truncated = False

    def skip(path: str, reason: str) -> None:
        nonlocal skipped_count
        skipped_count += 1
        _skip(skipped, path, reason)

    def walk(directory: Path, depth: int) -> None:
        nonlocal remaining, discovered, any_truncated
        try:
            items = sorted(
                directory.iterdir(),
                key=lambda item: (not item.is_dir(), item.name.lower()),
            )
        except OSError:
            skip(directory.relative_to(root).as_posix(), "unreadable")
            return
        for item in items:
            label = item.relative_to(root).as_posix()
            if item.is_symlink():
                skip(label, "symlink")
                continue
            if item.is_dir():
                if item.name in SKIP_DIRS:
                    skip(label, "ignored_dir")
                    continue
                if depth >= MAX_FOLDER_DEPTH:
                    skip(label, "too_deep")
                    continue
                walk(item, depth + 1)
                continue
            if not item.is_file():
                continue
            discovered += 1
            if _secret_name(item.name):
                skip(label, "secret")
                continue
            if len(files) >= MAX_FOLDER_FILES:
                skip(label, "limit")
                any_truncated = True
                continue
            if remaining <= 0:
                skip(label, "limit")
                any_truncated = True
                continue
            allow = min(MAX_ATTACH_BYTES, remaining)
            try:
                content, size, truncated, binary = _read_text(item, allow)
            except OSError:
                skip(label, "unreadable")
                continue
            if binary:
                skip(label, "binary")
                continue
            remaining -= len(content.encode("utf-8"))
            any_truncated = any_truncated or truncated
            files.append(
                {
                    "path": label,
                    "size": size,
                    "truncated": truncated,
                    "content": content,
                }
            )

    walk(folder, 1)
    if not files:
        raise HTTPException(
            status_code=400,
            detail="no attachable text files in folder: %s" % (rel_root or "."),
        )
    return {
        "kind": "folder",
        "path": rel_root or ".",
        "files": files,
        "skipped": skipped,
        "skipped_count": skipped_count,
        "total_files": discovered,
        "truncated": any_truncated,
    }


@router.get("/agent/workspace/attach", dependencies=[Depends(require_auth(Role.READER))])
def attach_workspace_path(path: str = Query(..., min_length=1)) -> Dict[str, Any]:
    """Return bounded text context for one file or folder in WORKSPACE_ROOT."""
    root, candidate = _root_and_candidate(path)
    if candidate.is_file():
        label = candidate.relative_to(root).as_posix()
        if _secret_label(label):
            raise HTTPException(
                status_code=400, detail="secret files cannot be attached: %s" % label
            )
        return _file_entry(candidate, label)
    if candidate.is_dir():
        return _folder_entries(candidate, root)
    raise HTTPException(status_code=404, detail="not found: %s" % path)


def _safe_label(raw: str, index: int) -> str:
    parts = []
    for part in (raw or "").replace("\\", "/").split("/"):
        part = part.replace("\x00", "").strip()
        if part in ("", ".", ".."):
            continue
        parts.append(part)
    return "/".join(parts) or "file-%d" % (index + 1)


def _derive_root(root: str, labels: List[str]) -> str:
    if root and _safe_label(root, 0):
        return _safe_label(root, 0)
    if labels:
        first = labels[0].split("/")[0]
        if len(labels[0].split("/")) > 1 and all(
            label == first or label.startswith(first + "/") for label in labels
        ):
            return first
    return "dropped"


async def _read_upload(upload: UploadFile, allow: int) -> bytes:
    chunks: List[bytes] = []
    total = 0
    limit = max(0, allow) + 1
    while total < limit:
        chunk = await upload.read(min(8192, limit - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


@router.post("/agent/workspace/upload", dependencies=[Depends(require_auth(Role.READER))])
async def upload_attachments(
    files: List[UploadFile] = File(...),
    paths: List[str] = Form(...),
    is_folder: bool = Form(False),
    root: str = Form(""),
) -> Dict[str, Any]:
    """Read browser-dropped files/folders into bounded context (no disk writes)."""
    if len(files) != len(paths):
        raise HTTPException(status_code=400, detail="files and paths must match")

    labels = [_safe_label(raw, index) for index, raw in enumerate(paths)]
    folder_mode = is_folder or len(files) > 1
    entries: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    skipped_count = 0
    remaining = MAX_FOLDER_TOTAL_BYTES
    max_files = MAX_FOLDER_FILES if folder_mode else 1

    def skip(path: str, reason: str) -> None:
        nonlocal skipped_count
        skipped_count += 1
        _skip(skipped, path, reason)

    for index, upload in enumerate(files):
        label = labels[index]
        if _secret_label(label):
            skip(label, "secret")
            continue
        if len(entries) >= max_files:
            skip(label, "limit")
            continue
        if remaining <= 0:
            skip(label, "limit")
            continue
        allow = min(MAX_ATTACH_BYTES, remaining)
        raw = await _read_upload(upload, allow)
        if _looks_binary(raw[:MAX_ATTACH_BYTES]):
            skip(label, "binary")
            continue
        truncated = len(raw) > allow
        content = raw[:allow].decode("utf-8", errors="replace")
        remaining -= len(content.encode("utf-8"))
        entries.append(
            {
                "path": label,
                "size": upload.size if upload.size is not None else len(raw),
                "truncated": truncated,
                "content": content,
            }
        )

    if not entries:
        reason = skipped[0]["reason"] if skipped else "empty"
        raise HTTPException(
            status_code=400, detail="no attachable text files were dropped (%s)" % reason
        )

    if not folder_mode:
        entry = entries[0]
        return {"kind": "file", **entry}

    return {
        "kind": "folder",
        "path": _derive_root(root, labels),
        "files": entries,
        "skipped": skipped,
        "skipped_count": skipped_count,
        "total_files": len(files),
        "truncated": any(entry["truncated"] for entry in entries)
        or skipped_count > 0,
    }
