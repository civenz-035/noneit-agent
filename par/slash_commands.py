"""Local slash commands added on top of the core REPL commands."""
from __future__ import annotations

from typing import Any, Callable

from par.client import ApiError

CommandResult = tuple[bool, bool, int]


def cmd_rename(ctx: Any) -> CommandResult:
    title = ctx.rest.strip()
    try:
        if not title:
            snapshot = ctx.client.get_session(ctx.session_id)
            current = str(
                snapshot.get("custom_title") or snapshot.get("title") or ""
            ).strip()
            if ctx.json_output:
                print_par_json({"title": current})
            elif current:
                ctx.renderer.status(f"title {current}")
            else:
                ctx.renderer.notice("This session has no title. Use /rename <title>.")
            return True, False, 0
        if len(title) > 120:
            ctx.renderer.error("Title must be at most 120 characters.")
            return True, False, 0
        ctx.client.patch_session(ctx.session_id, title=title)
        if ctx.json_output:
            print_par_json({"title": title})
        else:
            ctx.renderer.status(f"title {title}")
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def cmd_workspace(ctx: Any) -> CommandResult:
    target = ctx.rest.strip() or None
    try:
        payload = ctx.client.get_workspace(session_id=ctx.session_id, target=target)
        if ctx.json_output:
            print_par_json(payload)
        else:
            ctx.renderer.workspace(payload)
    except ApiError as exc:
        ctx.renderer.error(str(exc))
    return True, False, 0


def cmd_cls(ctx: Any) -> CommandResult:
    if ctx.json_output:
        return True, False, 0
    ctx.renderer.clear_screen()
    return True, False, 0


def print_par_json(payload: Any) -> None:
    from par.sessions import print_json

    print_json(payload)


def workspace_summary(client: Any, session_id: str) -> str:
    try:
        payload = client.get_workspace(session_id=session_id)
    except Exception:  # noqa: BLE001 - banner falls back gracefully
        return ""
    if not isinstance(payload, dict):
        return ""
    kind = str(payload.get("kind") or "local")
    node = str(payload.get("node") or "")
    display = str(payload.get("display_uri") or payload.get("root") or "-")
    parts = [kind]
    if node:
        parts.append(node)
    parts.append(display)
    if payload.get("is_default"):
        parts.append("(default)")
    return " · ".join(parts)


def cmd_cost(ctx: Any) -> CommandResult:
    limit = 10
    try:
        payload = ctx.client.get_costs(limit=limit)
    except ApiError as exc:
        status = getattr(exc, "status", 0)
        if status == 404:
            ctx.renderer.notice("Cost data is not available on this server.")
            return True, False, 0
        if status in (401, 403):
            # Auth rejected for this token; the server owns the reason.
            ctx.renderer.error(f"Costs unavailable ({exc}; HTTP {status}).")
            return True, False, 0
        ctx.renderer.error(str(exc))
        return True, False, 0
    if ctx.json_output:
        print_par_json(payload)
        return True, False, 0
    print_costs_summary(payload, ctx.renderer)
    return True, False, 0


def print_costs_summary(payload: dict[str, Any], renderer: Any) -> None:
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    total_tokens = usage.get("total_tokens", payload.get("total_tokens", 0))
    total_cost = usage.get(
        "total_cost", payload.get("total_cost", payload.get("total", 0))
    )
    renderer.line(
        renderer.bold("Costs") + f" · tokens {total_tokens} · cost {total_cost}"
    )
    recent = payload.get("recent") or payload.get("models") or []
    if not isinstance(recent, list) or not recent:
        renderer.line(renderer.dim("No recent usage rows."))
        return
    for row in recent[:10]:
        if not isinstance(row, dict):
            continue
        model = str(row.get("model") or row.get("name") or "-")
        tokens = row.get("tokens", row.get("total_tokens", "-"))
        cost = row.get("cost", row.get("total_cost", "-"))
        renderer.line(f"  {model:<24} {tokens!s:>10} {cost!s:>12}")


EXTRA_COMMANDS: dict[str, Callable[[Any], CommandResult]] = {
    "/rename": cmd_rename,
    "/workspace": cmd_workspace,
    "/cls": cmd_cls,
    "/cost": cmd_cost,
}


def register(handlers: dict[str, Callable[[Any], CommandResult]]) -> None:
    handlers.update(EXTRA_COMMANDS)
