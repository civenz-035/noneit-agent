"""Cross-platform path normalization and secret-access guards for workspaces."""
from pathlib import Path
import posixpath
import re
from typing import Iterable, Optional

_DRIVE_SFTP_RE = re.compile(r"^/?([A-Za-z]):(/.*)?$")
_DRIVE_MSYS_RE = re.compile(r"^/([A-Za-z])(/.*)?$")

# Safe template filenames that may be read/edited despite starting with `.env`.
_SAFE_ENV_FILENAMES = frozenset({".env.example", ".env.sample", ".env.template"})

# Basename/path patterns blocked from workspace file access.
_SENSITIVE_SUBSTRINGS = (
    "authorized_keys",
    "data/prompts",
    "auth_info_baileys",
)

_SENSITIVE_SUFFIXES = (
    ".enc",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
)


def _norm_slash(path_str: str) -> str:
    return (path_str or "").replace("\\", "/")


def is_sensitive_path(path_str: str) -> bool:
    """Return True if *path_str* targets a secret, key, or protected prompt file."""
    normalized = _norm_slash(path_str).strip().lower()
    if not normalized:
        return False

    parts = [p for p in normalized.split("/") if p and p != "."]
    basename = parts[-1] if parts else ""

    if basename in _SAFE_ENV_FILENAMES:
        return False

    if basename == ".env" or basename.startswith(".env."):
        return True

    if basename.startswith("id_") and (".ssh" in parts or "ssh" in parts):
        return True

    for pat in _SENSITIVE_SUBSTRINGS:
        if pat in normalized:
            return True

    for suffix in _SENSITIVE_SUFFIXES:
        if basename.endswith(suffix):
            return True

    return False


def assert_not_sensitive(path_str: str) -> None:
    """Raise PermissionError when *path_str* references a sensitive file."""
    if is_sensitive_path(path_str):
        raise PermissionError(
            f"Access denied: '{path_str}' is a protected or sensitive path"
        )


def resolve_local_path(
    root: Path,
    user_path: str,
    *,
    protected_dirs: Optional[Iterable[Path]] = None,
    check_sensitive: bool = False,
) -> Path:
    """Resolve *user_path* strictly inside local *root*."""
    root_resolved = Path(root).resolve()
    rel = user_path if user_path is not None else "."
    if check_sensitive:
        assert_not_sensitive(rel)

    candidate = (root_resolved / rel).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise PermissionError(
            f"Access denied: '{user_path}' is outside workspace root"
        ) from exc

    if protected_dirs:
        for item in protected_dirs:
            protected = Path(item).resolve()
            # Support both individual files and directories in protected list
            if candidate == protected:
                # Exact match: file or directory
                raise PermissionError(
                    f"'{user_path}' is protected: system prompt files can only be "
                    "edited from Settings > Prompt (SOUL.md / AGENTS.md)"
                )
            if protected.is_dir() and protected in candidate.parents:
                # Directory match: candidate is inside a protected directory
                raise PermissionError(
                    f"'{user_path}' is protected: system prompt files can only be "
                    "edited from Settings > Prompt (SOUL.md / AGENTS.md)"
                )
    return candidate


def to_windows_sftp_path(path_str: str) -> str:
    """Normalize ``C:/dir``, ``C:\\dir``, or ``/c/dir`` to ``/C:/dir`` for OpenSSH SFTP."""
    raw = _norm_slash(path_str).strip()
    if not raw:
        return "/"

    match = _DRIVE_SFTP_RE.match(raw)
    if match:
        drive = match.group(1).upper()
        rest = posixpath.normpath(match.group(2) or "/")
        if not rest.startswith("/"):
            rest = "/" + rest
        return f"/{drive}:{rest}"

    match = _DRIVE_MSYS_RE.match(raw)
    if match and (len(raw) == 2 or raw[2] == "/"):
        drive = match.group(1).upper()
        rest = posixpath.normpath(match.group(2) or "/")
        if not rest.startswith("/"):
            rest = "/" + rest
        return f"/{drive}:{rest}"

    return posixpath.normpath(raw if raw.startswith("/") else "/" + raw)


def to_msys_posix_path(path_str: str) -> str:
    """Normalize ``/C:/dir``, ``C:\\dir``, or ``C:/dir`` to ``/c/dir`` for POSIX bash."""
    raw = _norm_slash(path_str).strip()
    if not raw:
        return "/"

    match = _DRIVE_SFTP_RE.match(raw)
    if match:
        drive = match.group(1).lower()
        rest = posixpath.normpath(match.group(2) or "/")
        if rest == "/":
            return f"/{drive}"
        if not rest.startswith("/"):
            rest = "/" + rest
        return f"/{drive}{rest}"

    match = _DRIVE_MSYS_RE.match(raw)
    if match and (len(raw) == 2 or raw[2] == "/"):
        drive = match.group(1).lower()
        rest = posixpath.normpath(match.group(2) or "/")
        if rest == "/":
            return f"/{drive}"
        if not rest.startswith("/"):
            rest = "/" + rest
        return f"/{drive}{rest}"

    return posixpath.normpath(raw if raw.startswith("/") else "/" + raw)


def to_windows_native_path(path_str: str) -> str:
    """Normalize ``/C:/dir`` or ``/c/dir`` to ``C:\\dir`` for PowerShell."""
    sftp_path = to_windows_sftp_path(path_str)
    match = _DRIVE_SFTP_RE.match(sftp_path)
    if match:
        drive = match.group(1).upper()
        rest = (match.group(2) or "/").replace("/", "\\")
        if not rest.startswith("\\"):
            rest = "\\" + rest
        return f"{drive}:{rest}"
    return sftp_path.replace("/", "\\")


def resolve_remote_path(
    remote_root: str,
    user_path: str,
    platform_kind: str = "posix",
    *,
    check_sensitive: bool = False,
) -> str:
    """Resolve *user_path* strictly inside *remote_root* using POSIX normalization.

    Prevents ``../`` escape on both POSIX and Windows SFTP roots.
    """
    is_win = platform_kind == "windows"
    root_norm = (
        to_windows_sftp_path(remote_root)
        if is_win
        else posixpath.normpath(_norm_slash(remote_root).strip() or "/")
    )
    if not is_win and not root_norm.startswith("/"):
        root_norm = "/" + root_norm

    rel_raw = _norm_slash(user_path or ".").strip() or "."
    if check_sensitive:
        assert_not_sensitive(rel_raw)

    # Reject absolute escapes unless they are already normalized under root.
    if rel_raw.startswith("/") or (is_win and _DRIVE_SFTP_RE.match(rel_raw)):
        candidate = (
            to_windows_sftp_path(rel_raw)
            if is_win
            else posixpath.normpath(rel_raw)
        )
    else:
        if is_win:
            match = _DRIVE_SFTP_RE.match(root_norm)
            if match:
                drive = match.group(1).upper()
                base_rest = match.group(2) or "/"
                joined = posixpath.normpath(posixpath.join(base_rest, rel_raw))
                if not joined.startswith("/"):
                    joined = "/" + joined
                candidate = f"/{drive}:{joined}"
            else:
                candidate = posixpath.normpath(posixpath.join(root_norm, rel_raw))
        else:
            candidate = posixpath.normpath(posixpath.join(root_norm, rel_raw))

    root_cmp = root_norm.rstrip("/") or "/"
    cand_cmp = candidate.rstrip("/") or "/"
    if is_win:
        in_root = cand_cmp.lower() == root_cmp.lower() or cand_cmp.lower().startswith(
            root_cmp.lower() + "/"
        )
    else:
        prefix = "/" if root_cmp == "/" else root_cmp + "/"
        in_root = cand_cmp == root_cmp or cand_cmp.startswith(prefix)

    if not in_root:
        raise PermissionError(
            f"Access denied: '{user_path}' is outside workspace root '{remote_root}'"
        )
    return candidate


__all__ = [
    "assert_not_sensitive",
    "is_sensitive_path",
    "resolve_local_path",
    "resolve_remote_path",
    "to_msys_posix_path",
    "to_windows_native_path",
    "to_windows_sftp_path",
]
