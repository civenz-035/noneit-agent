"""Live follow of a shared session and @file attachment parsing."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from par.client import ParClient
from par.events import handle_event
from par.render import Renderer

_REF_RE = re.compile(r"""(?:^|(?<=\s))@(?:"([^"]+)"|'([^']+)'|(\S+))""")


def extract_attachment_refs(
    text: str,
    cwd: Path | None = None,
) -> tuple[str, list[Path], list[str]]:
    """Find @path mentions of existing files; return cleaned text, files, missing."""
    base = Path.cwd() if cwd is None else Path(cwd)
    files: list[Path] = []
    missing: list[str] = []
    removals: list[tuple[int, int]] = []
    seen = set()
    for match in _REF_RE.finditer(text):
        raw_path = match.group(1) or match.group(2) or match.group(3) or ""
        if not raw_path:
            continue
        candidate = Path(raw_path).expanduser()
        resolved = candidate if candidate.is_absolute() else (base / candidate)
        try:
            resolved = resolved.resolve()
        except OSError:
            pass
        if resolved.is_file():
            if resolved not in seen:
                seen.add(resolved)
                files.append(resolved)
            removals.append((match.start(), match.end()))
        else:
            missing.append(raw_path)
    if removals:
        parts: list[str] = []
        cursor = 0
        for start, end in sorted(removals):
            parts.append(text[cursor:start])
            cursor = end
        parts.append(text[cursor:])
        text = "".join(parts)
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return text, files, missing


def attachment_ids_from_response(response: dict[str, Any]) -> tuple[list[str], list[str]]:
    ids: list[str] = []
    errors: list[str] = []
    for item in response.get("attachments") or []:
        if isinstance(item, dict):
            item_id = item.get("id") or item.get("attachment_id")
            if item_id:
                ids.append(str(item_id))
    for error in response.get("errors") or []:
        if isinstance(error, dict):
            name = error.get("filename") or error.get("name") or "file"
            message = error.get("error") or error.get("message") or "rejected"
            errors.append(f"{name}: {message}")
        else:
            errors.append(str(error))
    return ids, errors


def attach_session(
    client: ParClient,
    session_id: str,
    renderer: Renderer,
    *,
    after: int | None = None,
    follow: bool = True,
    verbose: bool = False,
    quiet: bool = False,
    show_history: bool = False,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    on_status: Callable[[str], None] | None = None,
) -> int:
    snapshot = client.get_session(session_id)
    if show_history:
        renderer.history(snapshot.get("messages") or [])
    active = snapshot.get("active_turn") if isinstance(snapshot.get("active_turn"), dict) else {}
    if after is None:
        start = active.get("start_event_id")
        if start is not None:
            after = max(0, int(start) - 1)
        else:
            after = int(snapshot.get("last_event_id") or 0)
    if not quiet:
        message = f"Attached to session {session_id}"
        if active and active.get("turn_id"):
            message += f" · active turn {active.get('turn_id')}"
        if follow:
            message += " · Ctrl-C to detach"
        renderer.status(message)
    tracker = None
    try:
        for envelope in client.iter_events(
            session_id,
            after=after,
            follow=follow,
            on_status=on_status,
        ):
            if on_event is not None:
                on_event(envelope)
            tracker = handle_event(
                envelope,
                renderer,
                tracker,
                show_user=True,
                verbose=verbose,
            )
            if tracker.terminal or tracker.saw_end:
                tracker = None
    except KeyboardInterrupt:
        if not quiet:
            renderer.status("Detached")
        return 130
    return 0
