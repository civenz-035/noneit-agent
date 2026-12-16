#!/usr/bin/env python3
"""Standalone MCP stdio server: propose UI variants, preview locally, apply on confirm.

Runs with the standard library only (no `mcp` package needed). Speaks MCP
JSON-RPC 2.0 over stdio, the same dialect as the personal-agent MCP client.

Environment variables:
  UI_PROPOSALS_WORKSPACE_ROOT  workspace the tools may write into (default: cwd)
  UI_PROPOSALS_PROMPTS_DIR     write-protected dir (default: <workspace>/data/prompts)
  UI_PROPOSALS_STORE_PATH      proposal JSON file (default: <workspace>/.ui-proposals/active.json)
  UI_PROPOSALS_PORT            preview port (default 8765; falls back to a free port)
  UI_PROPOSALS_OPEN_BROWSER    "1" (default) opens the preview once, in the default browser
"""
from __future__ import annotations

import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from preview import PreviewServer  # noqa: E402
from proposals import (  # noqa: E402
    ProposalStore,
    apply_variant,
    resolve_safe_target,
)

PROTOCOL_VERSION = "2024-11-05"

VARIANT_REQUIRED = ("id", "title", "description", "code_content")


class Config:
    def __init__(self) -> None:
        self.workspace_root = Path(
            os.environ.get("UI_PROPOSALS_WORKSPACE_ROOT", os.getcwd())
        ).resolve()
        self.prompts_dir = Path(
            os.environ.get(
                "UI_PROPOSALS_PROMPTS_DIR", self.workspace_root / "data" / "prompts"
            )
        ).resolve()
        self.store_path = Path(
            os.environ.get(
                "UI_PROPOSALS_STORE_PATH",
                self.workspace_root / ".ui-proposals" / "active.json",
            )
        )
        self.port = int(os.environ.get("UI_PROPOSALS_PORT", "8765"))
        self.open_browser = os.environ.get("UI_PROPOSALS_OPEN_BROWSER", "1") not in ("0", "false")


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "propose_ui_variants",
        "description": (
            "Propose 2-3 UI design variants (full HTML) for a target file. Opens a local "
            "preview page in the user's browser where they can compare the variants and "
            "confirm one; confirming writes the file (with a backup) via apply_ui_variant."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_file_path": {
                    "type": "string",
                    "description": "Workspace-relative path of the file the user will replace.",
                },
                "variants": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": 'Unique id, e.g. "variant-1".'},
                            "title": {"type": "string", "description": "Short descriptive title."},
                            "description": {"type": "string", "description": "Design rationale."},
                            "code_content": {"type": "string", "description": "Full HTML document."},
                        },
                        "required": ["id", "title", "description", "code_content"],
                    },
                    "description": "List of 2-3 proposed options.",
                },
            },
            "required": ["target_file_path", "variants"],
        },
    },
    {
        "name": "get_ui_proposal",
        "description": "Return the active UI proposal, or null when none is pending.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "apply_ui_variant",
        "description": (
            "Apply one confirmed variant of the active proposal to its target file. "
            "Creates a timestamped backup first and rolls back if the write fails."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "variant_id": {"type": "string", "description": "Id of the confirmed variant."},
                "target_file_path": {
                    "type": "string",
                    "description": "Optional; must match the active proposal when given.",
                },
            },
            "required": ["variant_id"],
        },
    },
    {
        "name": "clear_ui_proposal",
        "description": "Discard the active UI proposal without writing anything.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class UIServer:
    """MCP JSON-RPC 2.0 handler over stdio for UI proposals."""

    def __init__(self, config: Optional[Config] = None) -> None:
        self.config = config or Config()
        self.store = ProposalStore(self.config.store_path)
        self.preview: Optional[PreviewServer] = None
        self._browser_opened = False

    # -- MCP plumbing -----------------------------------------------------

    def handle_message(self, msg: Any) -> Optional[Dict[str, Any]]:
        """Handle one decoded JSON-RPC message; None when no response is due."""
        if not isinstance(msg, dict):
            return None
        method = msg.get("method")
        req_id = msg.get("id")
        if method == "initialize":
            return self._result(req_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "ui-proposals", "version": "1.0.0"},
            })
        if method is None or req_id is None:
            return None  # notification or malformed; nothing to answer
        if method == "ping":
            return self._result(req_id, {})
        if method == "tools/list":
            return self._result(req_id, {"tools": TOOL_DEFINITIONS})
        if method == "tools/call":
            return self._result(req_id, self._call_tool(msg.get("params") or {}))
        return self._error(req_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _result(req_id: Any, result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def _content(self, text: str, is_error: bool = False) -> Dict[str, Any]:
        return {"content": [{"type": "text", "text": text}], "isError": is_error}

    def _call_tool(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        try:
            if name == "propose_ui_variants":
                return self._content(self.tool_propose(args))
            if name == "get_ui_proposal":
                return self._content(self.tool_get())
            if name == "apply_ui_variant":
                return self._content(self.tool_apply(args))
            if name == "clear_ui_proposal":
                self.store.clear_proposal()
                return self._content("Cleared the active UI proposal.")
            return self._content(f"Error: unknown tool '{name}'", is_error=True)
        except (ValueError, PermissionError, LookupError, OSError) as exc:
            return self._content(f"Error: {exc}", is_error=True)

    # -- tools ------------------------------------------------------------

    def tool_propose(self, args: Dict[str, Any]) -> str:
        target_file_path = str(args.get("target_file_path") or "")
        variants = args.get("variants")
        if not isinstance(variants, list):
            raise ValueError("variants must be a list of 2-3 options")
        if not 2 <= len(variants) <= 3:
            raise ValueError("variants must contain between 2 and 3 options")
        cleaned: List[Dict[str, Any]] = []
        seen_ids = set()
        for variant in variants:
            if not isinstance(variant, dict):
                raise ValueError("each variant must be an object")
            missing = [k for k in VARIANT_REQUIRED if not str(variant.get(k) or "").strip()]
            if missing:
                raise ValueError(f"variant missing required fields: {', '.join(missing)}")
            vid = str(variant["id"])
            if vid in seen_ids:
                raise ValueError(f"duplicate variant id '{vid}'")
            seen_ids.add(vid)
            cleaned.append({k: str(variant[k]) for k in VARIANT_REQUIRED})
        resolve_safe_target(target_file_path, self.config.workspace_root)  # fail early

        proposal = self.store.save_proposal(target_file_path, cleaned)
        url = self._ensure_preview()
        if self.config.open_browser and not self._browser_opened:
            self._browser_opened = True
            try:
                webbrowser.open(url)
            except Exception:
                pass  # the URL is in the reply either way
        return (
            f"Saved UI proposal {proposal['proposal_id']} with {len(cleaned)} variants "
            f"for '{target_file_path}'. Preview and confirm at: {url}"
        )

    def tool_get(self) -> str:
        return json.dumps(self.store.get_proposal(), ensure_ascii=False)

    def tool_apply(self, args: Dict[str, Any]) -> str:
        variant_id = str(args.get("variant_id") or "")
        if not variant_id:
            raise ValueError("variant_id is required")
        target_file_path = args.get("target_file_path")
        result = apply_variant(
            self.store,
            self.config.workspace_root,
            self.config.prompts_dir,
            variant_id,
            str(target_file_path) if target_file_path else None,
        )
        return json.dumps(result, ensure_ascii=False)

    def _ensure_preview(self) -> str:
        if self.preview is None:
            self.preview = PreviewServer(
                self.store, self.config.workspace_root, self.config.prompts_dir,
                port=self.config.port,
            )
            return self.preview.start()
        return self.preview.url


def main() -> int:
    server = UIServer()
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            response = server.handle_message(msg)
        except Exception as exc:  # never crash the stdio loop
            req_id = msg.get("id") if isinstance(msg, dict) else None
            if req_id is not None:
                response = UIServer._error(req_id, -32603, f"Internal error: {exc}")
            else:
                response = None
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    if server.preview is not None:
        server.preview.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
