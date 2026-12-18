# High-Priority Sprint 1 (Time-boxed): Upgrade `Open file` Viewer into Full Code Editor + Fix `open_preview` Visibility

Read `AGENTS.md` and `session_joint.md` briefly, then execute directly and efficiently (use fast `pytest` TestClient tests; do NOT spend time spinning up background uvicorn smoke servers):

## 1. Backend File Save API (`app/api/routes/workspace.py`)
- Add `PUT /api/agent/workspace/file` accepting `{ path, content, expected_mtime? }`:
  - Enforce existing auth guards and strict workspace root sandboxing (reject `..`, symlinks outside root, binary overwrite hazards, and payloads > 2 MB).
  - Write UTF-8 atomically (or cleanly preserving line endings) and return updated `{ path, size, mtime }`. Return HTTP `409` if `expected_mtime` is provided and file changed on disk, preventing accidental overwrite of concurrent agent edits.

## 2. Frontend Full Code Editor (`web/js/editor.js` integrated into `web/js/files.js`)
Upgrade the right-hand `#files-viewer` pane inside `Open file` from read-only text into a real code editor:
- **Engine**: Load **Monaco Editor** via CDN AMD loader (`vs/loader.js`) with a clean graceful fallback `<textarea>` code editor if offline/CDN blocked, keeping the repo's zero-bundler vanilla JS architecture intact.
- **Syntax Highlighting & Autocomplete**:
  - Auto-detect language from file extension (`.py`, `.js`, `.ts`, `.html`, `.css`, `.json`, `.md`, `.sh`, `.yaml`, `.toml`).
  - Enable dark theme (`vs-dark` matching PAR UI), line numbers, bracket pair colorization, native IntelliSense/autocomplete for JS/TS/HTML/CSS/JSON, plus a lightweight word/keyword completion provider for Python/Shell/Markdown based on open file symbols and language keywords!
- **Editor UX & Lifecycle**:
  - Top file header bar: breadcrumb path, language badge, dirty-state dot (`●` when unsaved), **`Save` button (`Ctrl+S` / `Cmd+S`)**, and **`Reload from disk`** button.
  - Warn or preserve dirty buffer when switching files in the left tree; resize cleanly via `ResizeObserver` and dispose cleanly via `PARWorkspace.registerLifecycle` hooks.

## 3. Quick Tool Visibility Fix (`open_preview`)
- Check why the runtime agent reported `open_preview` missing: ensure `open_preview` is registered in every active `ToolRegistry` route (`/api/agent/*` & `/api/shared/sessions/*`) and auto-merged into legacy `enabled_tools` lists in frontend/backend unless explicitly disabled.

## 4. Fast Verification
- Add focused `pytest` unit tests for `PUT /api/agent/workspace/file` (save success, `409` mtime conflict, `400/403` path traversal rejection) and `open_preview` schema presence.
- Run `python -m pytest -q` and `python scripts/handoff.py --write --tests` (must exit 0).
