"""Workspace session binding and node discovery calls for the par client."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote


class WorkspaceApiMixin:
    """Adds per-session workspace endpoints to ParClient."""

    def list_workspace_nodes(self, probe: bool = False) -> list[dict[str, Any]]:
        params = {"probe": "true"} if probe else None
        body = self.request("GET", "/api/agent/workspace/nodes", params=params) or {}
        nodes = body.get("nodes") if isinstance(body, dict) else body
        return list(nodes or [])

    def list_workspace_bookmarks(
        self,
        target: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if target:
            params["target"] = target
        if session_id:
            params["session_id"] = session_id
        return self.request(
            "GET", "/api/agent/workspace/bookmarks", params=params
        ) or {}

    def set_session_workspace(
        self,
        session_id: str,
        *,
        kind: str,
        root: str,
        node: str | None = None,
        verify: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"kind": kind, "root": root, "verify": bool(verify)}
        if node:
            body["node"] = node
        path = f"/api/agent/sessions/{quote(str(session_id), safe='')}/workspace"
        return self.request("PUT", path, json_body=body) or {}

    def reset_session_workspace(self, session_id: str) -> dict[str, Any]:
        path = f"/api/agent/sessions/{quote(str(session_id), safe='')}/workspace"
        return self.request("DELETE", path) or {}
