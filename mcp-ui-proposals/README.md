# UI Proposals — standalone MCP server

A separate, dependency-free MCP stdio server that adds the "propose UI variants →
preview in browser → confirm → write file" workflow to **any** MCP client. It is
intentionally independent of the personal-agent built-in UI Proposals feature
(`app/tools/builtin/ui_proposals.py` + the `/ui/` preview drawer), which stays
untouched — the two can run side by side.

## What it exposes

| Tool | Behaviour |
|---|---|
| `propose_ui_variants` | Stores 2–3 HTML variants for a workspace-relative target file, starts a local preview page (`http://127.0.0.1:8765/` by default) and opens it in the default browser once per process. READ-ONLY: nothing is written yet. |
| `get_ui_proposal` | Returns the active proposal JSON, or `null`. |
| `apply_ui_variant` | Writes the confirmed variant to the target file: timestamped backup under `.backups/ui-proposals/`, atomic write (temp + `os.replace`), rollback on failure. WRITE. |
| `clear_ui_proposal` | Discards the active proposal. |

Path guards mirror the built-in feature: the target must resolve inside the
workspace root and may never sit inside the protected prompts directory.

## Implementation

Python 3.9+ standard library only — no `pip install`, no `mcp` package. The
server speaks MCP JSON-RPC 2.0 over stdio (`initialize`, `tools/list`,
`tools/call`, `ping`), one JSON message per line.

State is a JSON file (`.ui-proposals/active.json` in the workspace) instead of
process memory, so the preview page (its own tiny localhost HTTP server) and the
agent share the same proposal.

## Register with personal-agent

Add to `data/mcp_servers.json` (the M14 MCP client config):

```json
[
  {
    "name": "ui-proposals",
    "transport": "stdio",
    "command": "python",
    "args": ["mcp-ui-proposals/server.py"],
    "cwd": ".",
    "risk_level": "WRITE"
  }
]
```

The app wraps every tool from this server with the server-level `risk_level`,
so confirming a write goes through the normal approval policy.

## Register with other MCP clients

Any client that launches stdio servers works, e.g. Claude Desktop:

```json
{
  "mcpServers": {
    "ui-proposals": {
      "command": "python",
      "args": ["/absolute/path/to/mcp-ui-proposals/server.py"]
    }
  }
}
```

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `UI_PROPOSALS_WORKSPACE_ROOT` | current directory | Root the tools may read/write inside. |
| `UI_PROPOSALS_PROMPTS_DIR` | `<workspace>/data/prompts` | Write-protected directory. |
| `UI_PROPOSALS_STORE_PATH` | `<workspace>/.ui-proposals/active.json` | Proposal state file. |
| `UI_PROPOSALS_PORT` | `8765` | Preview port; falls back to a free port when busy. |
| `UI_PROPOSALS_OPEN_BROWSER` | `1` | Set `0` to only return the preview URL. |

## Manual run

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python mcp-ui-proposals/server.py
```

Tests: `python -m pytest tests/test_ui_proposals_mcp.py -q`
