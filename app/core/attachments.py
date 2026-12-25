"""Device attachments: validate, store, thumbnail and feed images/text to a turn."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import get_settings

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_IMAGES_PER_SESSION = 5
MAX_IMAGE_EDGE = 20_000
THUMB_EDGE = 320
MAX_TEXT_CHARS_PER_FILE = 200_000
MAX_TEXT_CHARS_TOTAL = 400_000

_SESSION_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_TEXT_EXT_MIME = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".ts": "text/typescript",
    ".html": "text/html",
    ".css": "text/css",
    ".xml": "text/xml",
    ".log": "text/plain",
}

_NON_VISION_MARKERS = (
    "glm",
    "deepseek",
    "coder",
    "code-",
    "-code",
    "text-only",
    "llama-3",
    "mixtral",
    "math",
)

_lock = threading.Lock()


class AttachmentError(ValueError):
    """Raised when an uploaded or referenced attachment is not acceptable."""


def _root(root: Optional[Path] = None) -> Path:
    return Path(root) if root is not None else Path(get_settings().attachments_dir)


def _session_dir(session_id: str, root: Optional[Path] = None) -> Path:
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]
    return _root(root) / digest


def _clean_filename(raw_name: str) -> str:
    name = (raw_name or "").replace("\\", "/").split("/")[-1].strip()
    if not name or name in {".", ".."} or name.startswith("."):
        raise AttachmentError("hidden files are not allowed")
    if len(name) > 200:
        name = name[-200:]
    return name


def _safe_ext(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix or ""):
        return suffix
    return ""


def _detect_image(data: bytes) -> Optional[str]:
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            probe.verify()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return None
    if fmt in {"PNG", "JPEG", "GIF", "WEBP"}:
        return fmt
    return None


def _reject_svg(data: bytes) -> None:
    head = data[:4096].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:8192].lower()):
        raise AttachmentError("SVG files are not allowed")


def _image_kind_and_bytes(data: bytes) -> Tuple[str, bytes, int, int, bytes]:
    from PIL import Image, ImageOps

    if len(data) > MAX_IMAGE_BYTES:
        raise AttachmentError(f"image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)}MB")
    fmt = _detect_image(data)
    if fmt is None:
        raise AttachmentError("file is not a valid PNG, JPEG, GIF or WebP image")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            width, height = img.size
            if width < 1 or height < 1 or width > MAX_IMAGE_EDGE or height > MAX_IMAGE_EDGE:
                raise AttachmentError("image dimensions are out of range")
            oriented = ImageOps.exif_transpose(img)
            clean = oriented.copy()
            clean.info.pop("exif", None)
            clean.info.pop("icc_profile", None)
            out = io.BytesIO()
            if fmt == "JPEG":
                clean.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
                mime = "image/jpeg"
            elif fmt == "PNG":
                clean.save(out, format="PNG", optimize=True)
                mime = "image/png"
            elif fmt == "WEBP":
                clean.save(out, format="WEBP", quality=92)
                mime = "image/webp"
            else:
                if getattr(img, "n_frames", 1) > 1:
                    frames = []
                    for index in range(img.n_frames):
                        img.seek(index)
                        frames.append(img.convert("RGBA").copy())
                    frames[0].save(
                        out,
                        format="GIF",
                        save_all=True,
                        append_images=frames[1:],
                        loop=img.info.get("loop", 0),
                    )
                else:
                    clean.convert("RGBA").save(out, format="GIF")
                mime = "image/gif"
            thumb = oriented.copy()
            thumb.thumbnail((THUMB_EDGE, THUMB_EDGE))
            thumb_buf = io.BytesIO()
            if thumb.mode in {"RGBA", "LA", "P"}:
                thumb = thumb.convert("RGBA")
            else:
                thumb = thumb.convert("RGB")
            thumb.save(thumb_buf, format="JPEG", quality=80)
            return mime, out.getvalue(), width, height, thumb_buf.getvalue()
    except AttachmentError:
        raise
    except Exception as exc:
        raise AttachmentError(f"invalid image: {exc}") from exc


def _validate_text(filename: str, data: bytes) -> Tuple[str, str]:
    mime = _TEXT_EXT_MIME.get(_safe_ext(filename), "text/plain")
    if b"\x00" in data[:8192]:
        raise AttachmentError("binary files cannot be attached")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AttachmentError("binary files cannot be attached") from exc
    return mime, data.decode("utf-8")


def _session_image_count(session_id: str, root: Optional[Path] = None) -> int:
    folder = _session_dir(session_id, root)
    if not folder.exists():
        return 0
    count = 0
    for meta_path in folder.glob("*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("kind") == "image":
            count += 1
    return count


def save_upload(
    session_id: str,
    filename: str,
    data: bytes,
    root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate one device upload and store it outside the workspace."""
    if not session_id or not re.fullmatch(r"[A-Za-z0-9._:\-]{1,128}", session_id):
        raise AttachmentError("invalid session_id")
    name = _clean_filename(filename)
    if len(data) > MAX_FILE_BYTES:
        raise AttachmentError(f"file is larger than {MAX_FILE_BYTES // (1024 * 1024)}MB")
    if not data:
        raise AttachmentError("file is empty")
    _reject_svg(data)

    fmt = _detect_image(data)
    if fmt:
        mime, stored, width, height, thumb = _image_kind_and_bytes(data)
        kind = "image"
        ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}[mime]
    else:
        mime, _text = _validate_text(name, data)
        stored = data
        width = height = 0
        thumb = b""
        kind = "text"
        ext = _safe_ext(name) or ".txt"

    attachment_id = secrets.token_hex(12)
    folder = _session_dir(session_id, root)
    folder.mkdir(parents=True, exist_ok=True)
    with _lock:
        if kind == "image" and _session_image_count(session_id, root) >= MAX_IMAGES_PER_SESSION:
            raise AttachmentError(f"at most {MAX_IMAGES_PER_SESSION} images per chat")
        blob_path = folder / f"{attachment_id}{ext}"
        blob_path.write_bytes(stored)
        if thumb:
            (folder / f"{attachment_id}.thumb.jpg").write_bytes(thumb)
        meta = {
            "id": attachment_id,
            "session_id": session_id,
            "name": name,
            "kind": kind,
            "mime": mime,
            "size": len(stored),
            "sha256": hashlib.sha256(stored).hexdigest(),
            "width": width,
            "height": height,
            "blob": blob_path.name,
            "thumb": f"{attachment_id}.thumb.jpg" if thumb else "",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        (folder / f"{attachment_id}.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
    return _public_meta(meta, has_thumb=bool(thumb))


def _public_meta(meta: Dict[str, Any], has_thumb: bool = False) -> Dict[str, Any]:
    return {
        "id": meta["id"],
        "session_id": meta["session_id"],
        "name": meta["name"],
        "kind": meta["kind"],
        "mime": meta["mime"],
        "size": meta["size"],
        "sha256": meta["sha256"],
        "width": meta["width"],
        "height": meta["height"],
        "url": f"/api/agent/attachments/{meta['session_id']}/{meta['id']}",
        "thumbnail_url": (
            f"/api/agent/attachments/{meta['session_id']}/{meta['id']}/thumb"
            if has_thumb or meta.get("thumb")
            else ""
        ),
    }


def _load_meta(session_id: str, attachment_id: str, root: Optional[Path] = None) -> Dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{24}", attachment_id or ""):
        raise AttachmentError("attachment not found")
    folder = _session_dir(session_id, root)
    meta_path = folder / f"{attachment_id}.json"
    if not meta_path.is_file():
        raise AttachmentError("attachment not found")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AttachmentError("attachment not found") from exc
    if meta.get("session_id") != session_id:
        raise AttachmentError("attachment not found")
    return meta


def get_attachment(
    session_id: str,
    attachment_id: str,
    variant: str = "blob",
    root: Optional[Path] = None,
) -> Tuple[Path, str]:
    meta = _load_meta(session_id, attachment_id, root)
    folder = _session_dir(session_id, root)
    if variant == "thumb":
        path = folder / (meta.get("thumb") or "")
        mime = "image/jpeg"
    else:
        path = folder / meta["blob"]
        mime = meta.get("mime", "application/octet-stream")
    if not path.is_file():
        raise AttachmentError("attachment not found")
    return path, mime


def public_attachment(session_id: str, attachment_id: str, root: Optional[Path] = None) -> Dict[str, Any]:
    meta = _load_meta(session_id, attachment_id, root)
    return _public_meta(meta, has_thumb=bool(meta.get("thumb")))


def list_attachments(session_id: str, root: Optional[Path] = None) -> List[Dict[str, Any]]:
    folder = _session_dir(session_id, root)
    if not folder.exists():
        return []
    items = []
    for meta_path in sorted(folder.glob("*.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("session_id") == session_id:
            items.append(_public_meta(meta, has_thumb=bool(meta.get("thumb"))))
    return items


def delete_attachment(session_id: str, attachment_id: str, root: Optional[Path] = None) -> bool:
    try:
        meta = _load_meta(session_id, attachment_id, root)
    except AttachmentError:
        return False
    folder = _session_dir(session_id, root)
    for name in (meta.get("blob"), meta.get("thumb"), f"{attachment_id}.json"):
        if not name:
            continue
        path = folder / name
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return True


def delete_session_attachments(session_id: str, root: Optional[Path] = None) -> None:
    folder = _session_dir(session_id, root)
    if not folder.exists():
        return
    for path in folder.iterdir():
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        pass


def model_supports_vision(model: Optional[str]) -> bool:
    if not model:
        return True
    lower = model.lower()
    return not any(marker in lower for marker in _NON_VISION_MARKERS)


def resolve_vision_model(model: Optional[str]) -> str:
    """Return a model that can read images, or raise a clear error."""
    if model_supports_vision(model):
        return model or ""
    fallback = (get_settings().vision_model or "").strip()
    if fallback and model_supports_vision(fallback):
        return fallback
    raise AttachmentError(
        f"Model '{model}' cannot read images. Pick a vision-capable model "
        "or set VISION_MODEL."
    )


def resolve_attachments(
    session_id: str,
    attachment_ids: Optional[List[str]],
    model: Optional[str],
    root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build prompt text, image content blocks and hash-only history notes."""
    ids: List[str] = []
    for raw in attachment_ids or []:
        if raw and raw not in ids:
            ids.append(str(raw))
    result: Dict[str, Any] = {
        "model": model or "",
        "text_context": "",
        "image_parts": [],
        "history_note": "",
        "kinds": [],
        "sha256s": [],
        "metas": [],
    }
    if not ids:
        return result

    metas = []
    image_count = 0
    for attachment_id in ids:
        meta = _load_meta(session_id, attachment_id, root)
        metas.append(meta)
        if meta["kind"] == "image":
            image_count += 1
    if image_count > MAX_IMAGES_PER_SESSION:
        raise AttachmentError(f"at most {MAX_IMAGES_PER_SESSION} images per message")

    text_parts: List[str] = []
    budget = MAX_TEXT_CHARS_TOTAL
    notes: List[str] = []
    for meta in metas:
        folder = _session_dir(session_id, root)
        path = folder / meta["blob"]
        if not path.is_file():
            raise AttachmentError(f"attachment '{meta['name']}' is missing")
        result["kinds"].append(meta["kind"])
        result["sha256s"].append(meta["sha256"])
        result["metas"].append(_public_meta(meta, has_thumb=bool(meta.get("thumb"))))
        notes.append(f"{meta['name']} (sha256:{meta['sha256'][:16]})")
        if meta["kind"] == "image":
            data = path.read_bytes()
            encoded = base64.b64encode(data).decode("ascii")
            result["image_parts"].append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{meta['mime']};base64,{encoded}"},
                }
            )
        else:
            if budget <= 0:
                text_parts.append(f"--- file: {meta['name']} (truncated: total limit reached) ---")
                continue
            content = path.read_bytes().decode("utf-8", errors="replace")
            allow = min(len(content), MAX_TEXT_CHARS_PER_FILE, budget)
            chunk = content[:allow]
            budget -= len(chunk)
            suffix = "\n(truncated)" if allow < len(content) else ""
            text_parts.append(
                f"--- file: {meta['name']} (sha256:{meta['sha256'][:16]}) ---\n{chunk}{suffix}"
            )

    if image_count:
        result["model"] = resolve_vision_model(model)
    if text_parts:
        result["text_context"] = "\n\n".join(text_parts)
    result["history_note"] = "[attachments: " + ", ".join(notes) + "]"
    return result
