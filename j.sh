#!/usr/bin/env bash
# ------------------------------------------------------------
# File: j.sh
# ------------------------------------------------------------
agent_dir="$HOME/projects/personal-agent"
cat << 'EOF' > "$agent_dir/docs/prompts/workspace-ui-upgrade.md"

# Personal-Agent Web UI Upgrade: Phased Master Prompts & QA Playbook

This specification and prompt playbook upgrades the `personal-agent` Web UI Workspace Pane across **4 isolated sessions** to prevent context pollution and attention dilution.

---

## Execution Protocol (How to Dispatch to Claude Opus)

Save this file inside the repository (recommended path: `docs/prompts/workspace-ui-upgrade.md`). Run **one phase per clean agent session**, committing changes and updating `session_joint.md` between sessions.

- **Session 1 (Build Phase 1):**
  > `Read AGENTS.md, session_joint.md, and docs/prompts/workspace-ui-upgrade.md. Execute ONLY Phase 1 (Multi-Tab Workspace Bar & Multi-Level File Tree). Do not implement Phase 2 or Phase 3 yet.`
- **Session 2 (Build Phase 2):**
  > `Read AGENTS.md, session_joint.md, and docs/prompts/workspace-ui-upgrade.md. Review what Phase 1 built, then execute ONLY Phase 2 (Responsive Preview Switcher & Smart UI Auto-Discovery).`
- **Session 3 (Build Phase 3):**
  > `Read AGENTS.md, session_joint.md, and docs/prompts/workspace-ui-upgrade.md. Review Phase 1 and Phase 2 exports, then execute ONLY Phase 3 (Built-in Browser, Shared Element Inspector & Comment-to-Chat).`
- **Session 4 (Independent QA & Security Audit):**
  > `Read AGENTS.md and docs/prompts/workspace-ui-upgrade.md. Act strictly as an independent QA & Security Auditor and execute Phase 4 across all modified frontend and backend files.`

---

## Global Architectural Guardrails (Mandatory Across All Phases)

1. **Repository Standards First:** Always inspect `AGENTS.md`, `session_joint.md`, existing `pytest` suites, and `scripts/handoff.py` before editing code.
2. **Vanilla Modular Frontend:** Match the existing modular JS/CSS architecture (`web/js/*.js`, `web/css/app.css`, `web/css/chat.css`). Do NOT introduce external frontend frameworks or heavy npm build toolchains unless already used by `web/`.
3. **Security & Path Sandboxing:** Every backend file, directory, discovery, or local-proxy endpoint MUST enforce existing authentication guards and strict workspace root path resolution (rejecting `..`, URL-encoded traversal, and symlinks pointing outside the authorized workspace root).
4. **Clean Handoff Gate:** At the end of every phase, run `python -m pytest -q` and `python scripts/handoff.py --check` (must exit `0`), remove any temporary debug files, and record newly created modules and public helper signatures in `session_joint.md`.

---

## Phase 1 Master Prompt: Workspace Multi-Tab Bar & Multi-Level `Open file` Tree

```markdown
# Role & Objective (Phase 1 of 4)
You are a Staff Full-Stack / Frontend Architect working inside `personal-agent`.
Your strictly scoped objective for Phase 1 is to implement:
1. **Workspace Multi-Tab Bar & `+` Add Menu** with global keyboard shortcuts.
2. **Multi-Level Collapsible Tree File Explorer** inside the `Open file` tab, backed by a secure, sandboxed file-tree API.

Do NOT implement the Responsive Device Switcher or Visual Element Inspector yet—keep the context focused and lay a clean, extensible tab/module foundation for Phases 2 and 3.

## Step 1: Codebase Audit
1. Read `AGENTS.md`, `session_joint.md`, and `scripts/handoff.py`.
2. Inspect `web/index.html`, `web/css/app.css`, `web/css/chat.css`, `web/js/core.js`, `web/js/workspace.js`, `web/js/review.js`, and existing file/workspace backend routes under `app/`.
3. Preserve mobile compatibility (`?mobile=1`) and existing `Review` / `Preview` entry points.

## Step 2: Workspace Multi-Tab Bar & `+` Add Menu
- **Top Tab Strip** (Right-hand Workspace Pane):
  - Support multiple simultaneous tabs with active tab styling, tab type icon, truncated title with full-title hover tooltip, close button (`x`), middle-click to close, horizontal overflow scrolling, and far-right pane collapse toggle button.
  - Persist open tabs and active tab selection per session in `sessionStorage` / `localStorage`.
  - Provide a clean tab lifecycle hook (`onMount`, `onActivate`, `onDestroy`) so future `Preview` and `Browser` tabs can register cleanup callbacks for iframes, observers, and event listeners.
- **`+` Add Tab Dropdown Menu**:
  - Clicking the `+` button next to the open tabs renders a dark-themed floating popover menu with exact icons, labels, and right-aligned shortcut badges:
    1. `Review` — Shortcut badge: `CTRL ALT R` (opens/focuses Review tab)
    2. `Browser` — Shortcut badge: `CTRL ALT B` (creates/focuses a Browser tab shell placeholder ready for Phase 3)
    3. `Terminal` — Shortcut badge: `CTRL ALT T` (opens/focuses Terminal pane wired to existing shell/terminal endpoints)
    4. `Open file` — Shortcut badge: `CTRL ALT P` (opens/focuses the Open file explorer tab)
  - Ensure the existing `Preview` tab also integrates cleanly as a first-class workspace tab without breaking `#view-tab-preview`.
  - Dismiss dropdown on outside click, `Escape`, or item selection.
  - Bind global `keydown` shortcuts for `Ctrl+Alt+R`, `Ctrl+Alt+B`, `Ctrl+Alt+T`, and `Ctrl+Alt+P`.

## Step 3: Multi-Level Tree Structure in `Open file`
- Upgrade `Open file` into a responsive split-view Explorer:
  - **Left Directory Tree Sidebar**:
    - Header showing active workspace root name (e.g., `personal-agent`).
    - Live search input (`Filter files`) at the top: filters visible tree items or queries backend fast-search, restoring the prior expanded tree state when cleared.
    - **Arbitrary-Depth Collapsible Tree**: Folders display right-chevron (`>`) when collapsed and down-chevron (`v`) when expanded, with clean vertical indentation guides.
    - **Lazy Loading & Heavy Folder Protection**: Fetch directory children lazily on expand (or bounded depth) so large directories (`.venv`, `.git`, `node_modules`, `__pycache__`) remain collapsed by default and never freeze the browser.
    - Sort folders first, then files alphabetically.
    - Render distinct file/folder icons (shell scripts `$_` for `.sh`, code files, markdown, generic files) and native/custom tooltips showing full untruncated filenames on hover.
    - Support keyboard navigation (`ArrowUp`, `ArrowDown`, `ArrowRight` expand, `ArrowLeft` collapse, `Enter` open).
  - **Right File Viewer Pane**:
    - Default empty state: folder icon + `Open file` + `Select a file to open`.
    - Selected file view: file path header, monospace code display with line numbers, and safe fallback messaging for binary or oversized files.
- **Backend File Tree & Content Endpoints**:
  - Strictly validate that all requested paths resolve inside the workspace root directory. Return HTTP `400`/`403` on any path traversal attempt.

## Step 4: Phase 1 Verification & Handoff
1. Add backend `pytest` unit tests covering directory tree listing, nested lazy-loading, binary/large file handling, and path-traversal rejection.
2. Run `python -m pytest -q` and `python scripts/handoff.py --check` (verify exit code `0`).
3. Update `session_joint.md` documenting the Workspace Tab Registry API and File Tree endpoints for Phase 2.
```

---

## Phase 2 Master Prompt: Responsive `Preview` Switcher & Smart UI Auto-Discovery

```markdown
# Role & Objective (Phase 2 of 4)
You are a Staff Full-Stack / Frontend Architect working inside `personal-agent`.
Building upon the Phase 1 Multi-Tab Workspace foundation, your strictly scoped objective for Phase 2 is to implement:
1. **Responsive Viewport Switcher (`Mobile` / `Tablet` / `Desktop`)** + **Smart Auto-Fit Scaling** + **Empty State** inside the `Preview` tab.
2. **3-Tier Smart UI Auto-Discovery** so opening a workspace folder automatically displays or offers its UI preview without manual setup.

## Step 1: Alignment Check
1. Read `AGENTS.md`, `session_joint.md` (review Phase 1 Tab Registry APIs), `web/js/workspace.js`, and existing `Preview` code (`#view-tab-preview`).

## Step 2: Responsive `Preview` Tab Control Bar & Real Viewport Resizing
Upgrade the `Preview` tab with a modern top control bar:
- **Left**: Globe icon + `App preview` (or active detected app name / URL).
- **Right Controls**:
  1. **Inspect / Attach Button** (square-with-cursor icon): Render button state/hook ready for Phase 3's shared Inspector module.
  2. **Expand / Fullscreen Toggle**: Expands the Preview container to full viewport overlay and restores back cleanly.
  3. **Device Viewport Switcher** (3 icon buttons with active pill highlight):
     - **Mobile**: Resizes the actual `<iframe class="preview-frame">` container to `390px x 844px` centered on a dark backdrop with subtle device frame styling.
     - **Tablet**: Resizes the actual `<iframe>` container to `820px x 1180px` centered.
     - **Desktop**: Expands the `<iframe>` container to `100% x 100%` fluid width and height.
     - *Critical Requirement*: Resize the real `<iframe>` dimensions (not just an image/screenshot) so CSS `@media` queries and `window.innerWidth` inside the target app respond authentically!
  4. **Reload Button**: Cleanly reloads the active preview iframe.
- **Smart Auto-Fit CSS Scaling & Phase 3 Geometry Export**:
  - Use a `ResizeObserver` on the Preview workspace container. Whenever the available pane width/height is smaller than the active device frame (`390px` or `820px` plus padding), calculate `scaleFactor = Math.min(1, availableWidth / targetWidth, availableHeight / targetHeight)` and apply `transform: scale(${scaleFactor})` with `transform-origin: top center`.
  - **MANDATORY EXPORT FOR PHASE 3**: Expose a clean helper method (e.g., `getViewportTransformState(tabId)` returning `{ deviceMode, viewportWidth, viewportHeight, scaleFactor, iframeRect }`) so Phase 3's Element Inspector can compute exact overlay coordinates without refactoring!
- **Bottom Bar**: Workspace folder name on bottom-left; quick-open buttons for `Open file` and `Terminal` on bottom-right.

## Step 3: 3-Tier Smart UI Auto-Discovery & Empty State
When a user opens or switches to a workspace folder, automatically invoke a lightweight backend discovery endpoint (`GET /api/workspace/preview-discover`):
- **Tier 1 — Running Local Server Match (Auto-Open Immediately)**:
  - Backend inspects active local listening HTTP processes whose working directory (`cwd`) matches or resides inside the current workspace folder (using safe OS process inspection without hanging). If an active port is found, return `{ status: "running", url: "http://127.0.0.1:<port>/..." }` and auto-load the Preview iframe immediately!
- **Tier 2 — Static Web Entry Match (Auto-Open Immediately)**:
  - If no running server is found, perform a fast shallow scan (max depth 2–3, skipping `.git`, `.venv`, `node_modules`) for standalone static `index.html` files (e.g., root `index.html`, `web/index.html`, `public/index.html`, `dist/index.html` that do not require unbuilt `.tsx`/`.vue` bundlers). Serve safely via an authenticated workspace static preview route and auto-load immediately!
- **Tier 3 — Unstarted App Project vs. True Empty State**:
  - **Detected Unstarted App** (e.g., `package.json` with `dev`/`start` script for Vite/Next/React, or FastAPI/Flask UI app): Render a smart discovery card showing the detected project path/framework, a **`Start Preview`** 1-click button, and an opt-in checkbox **`Auto-start preview for this workspace`** (persisted per workspace, never auto-executing untrusted folders without prior opt-in).
  - **No UI Detected (Default Empty State)**: Render the sleek dark empty state: centered Globe badge, heading `"Your build, brought to life."`, subtitle `"No preview is running. Start it to see the app."`, and action link `"Ask agent to set up preview >"` which populates/dispatches a setup request to the Agent Chat.

## Step 4: Phase 2 Verification & Handoff
1. Add `pytest` tests for the 3-tier UI discovery logic (mocking running CWD port match, static HTML detection, unstarted `package.json` detection, and path security).
2. Run `python -m pytest -q` and `python scripts/handoff.py --check` (verify exit code `0`).
3. Update `session_joint.md` with details on `getViewportTransformState()` and discovery endpoints for Phase 3.
```

---

## Phase 3 Master Prompt: Built-in `Browser`, Visual Element Inspector & Comment-to-Chat

```markdown
# Role & Objective (Phase 3 of 4)
You are a Staff Full-Stack / Frontend Architect working inside `personal-agent`.
Building upon Phases 1 and 2, your strictly scoped objective for Phase 3 is to implement:
1. **Full Built-in `Browser` Tab** (navigation controls, URL bar, device switcher, local-dev bridge).
2. **Shared Visual Element Inspector (`web/js/inspector.js`)** supporting Hover & 2-Step Touch **Element Details Cards** across BOTH `Preview` and `Browser` tabs.
3. **Inline Comment Popover -> Automatic Structured Context Attachment to Agent Chat**.

## Step 1: Alignment Check
1. Read `AGENTS.md` and `session_joint.md` (specifically inspect `getViewportTransformState()` from Phase 2 and the chat composer/attachment pipeline in `web/js/`).

## Step 2: Built-in `Browser` Tab & Iframe Inspection Bridge
- Complete the `Browser` workspace tab (`CTRL ALT B`):
  - Toolbar with Back (`<`), Forward (`>`), Reload, editable URL bar (defaulting sensibly, e.g., current local runtime URL or active workspace preview URL), optional Device Switcher, Inspect/Attach toggle button (turns cyan/accent when active), and More (`...`) menu.
- **Same-Origin & Local-Dev Inspection Support**:
  - For same-origin URLs, attach inspection listeners directly via `iframe.contentDocument` / `contentWindow`.
  - For local development servers on other localhost ports, provide a lightweight, strictly auth-guarded local-only proxy or injected `window.postMessage` helper bridge (blocking external SSRF targets—allow only authorized loopback/workspace targets per repo security rules) so element inspection works seamlessly across local ports.

## Step 3: Shared Visual Element Inspector (Hover, Touch & Scale Math)
Build `web/js/inspector.js` and wire it to the Inspect Toggle button in both `Preview` and `Browser` tabs:
- **Scale-Aware Coordinate Mapping (CRITICAL)**:
  - Read `scaleFactor` and `iframeRect` from Phase 2's `getViewportTransformState()`.
  - Compute overlay highlight box coordinates as:
    - `overlayLeft = iframeOffsetLeft + (elRect.left * scaleFactor)`
    - `overlayTop = iframeOffsetTop + (elRect.top * scaleFactor)`
    - `overlayWidth = elRect.width * scaleFactor`
    - `overlayHeight = elRect.height * scaleFactor`
  - Ensure pixel-perfect alignment whether in `100%` Desktop mode or scaled-down Mobile/Tablet mode, including on scroll/resize!
- **Element Details Floating Card**:
  - **Mouse Pointer**: Moving cursor highlights the hovered element's bounding box and anchors a floating **Element Details Card** near the element (auto-flipping top/bottom/left/right so it never clips outside the pane).
  - **Touch Pointer (`pointerType === "touch"`)**: Implement **2-Step Tap**:
    - *Tap 1* on an element: Suppresses default click, highlights the element, and shows the Element Details Card.
    - *Tap 2* on the same highlighted element (or tapping a `"Comment"` action on the card): Opens the Comment Popover.
  - **Details Card Exact Fields**:
    - Header left: `tagName` + `#id` + `.classList` (e.g., `button#view-tab-preview.view-tab`); Header right: exact `width x height` dimensions (e.g., `37.85 x 36`).
    - Styles section: `Color` (rendered color square swatch + hex value), `Font` (`fontSize` + `fontFamily`), `Padding`.
    - `ACCESSIBILITY` divider section: `Name` (resolved `aria-label` / `aria-labelledby` / `alt` / trimmed text), `Role` (explicit `role` or implicit ARIA role), `Keyboard-focusable` (boolean check icon).

## Step 4: Click Interception, Inline Comment Popover & Auto-Attach to Chat
- **Strict Navigation Suppression**: While Inspect Mode is active, clicking ANY `<button>`, `<a href>`, `<input>`, or form element inside the iframe MUST call `event.preventDefault()` and `event.stopPropagation()` (in capture phase) so the page never navigates away.
- **Inline Comment Popover**:
  - Clicking a highlighted element transitions the tooltip into a dark floating **Comment Popover**:
    - Reference header bar displaying concise unique CSS selector (e.g., `#view-tab-preview`, or fallback unambiguous selector like `header > nav > button:nth-of-type(2)` when no ID exists).
    - Auto-focused text input (`placeholder="Describe what to change..."`).
    - Submit check button (`✓`). Pressing `Enter` (without Shift) or clicking `✓` submits; pressing `Escape` closes the popover cleanly.
- **Auto-Attach / Send to Agent Chat**:
  - On submit, build a rich structured context object:
    ```json
    {
      "type": "ui_element_comment",
      "source": "preview",
      "pageUrl": "http://127.0.0.1:8142/ui/?mobile=1",
      "deviceMode": "mobile",
      "viewportSize": "390x844",
      "selector": "#view-tab-preview",
      "domPath": "body > div.topbar > button#view-tab-preview",
      "dimensions": "37.85x36",
      "computedStyles": { "color": "#9A9A9A", "font": "13px Segoe UI", "padding": "6px 10px" },
      "accessibility": { "name": "Preview", "role": "button", "keyboardFocusable": true },
      "outerHtmlSnippet": "<button id=\"view-tab-preview\" class=\"view-tab\">...</button>",
      "userComment": "please change the image icon to ..."
    }
    ```
  - Automatically attach this item into the left-pane Agent Chat composer (rendering a sleek removable UI Element Attachment Chip showing selector + device badge + comment preview, and formatting the full structured DOM/viewport metadata into the outgoing agent prompt payload; support configurable immediate-send or composer-attach matching existing chat UX).
  - Exit Inspect Mode cleanly after submission.

## Step 5: Phase 3 Verification & Handoff
1. Add automated tests covering selector generation fallbacks, local proxy security/SSRF blocking (if proxy route added), and chat payload formatting.
2. Run `python -m pytest -q` and `python scripts/handoff.py --check` (verify exit code `0`).
3. Update `session_joint.md` summarizing the completed 3-phase implementation.
```

---

## Phase 4 Independent QA & Security Audit Prompt

```markdown
# Role & Objective (Phase 4 of 4 — Independent QA & Security Audit)
You are an independent Senior QA Automation & Security Review Engineer auditing the newly implemented Workspace UI upgrades in `personal-agent`:
1. Multi-Tab Workspace Bar & `+` Add Menu (`CTRL+ALT+R/B/T/P`)
2. Multi-Level `Open file` Tree Explorer & Backend Sandboxing
3. Responsive `Preview` Viewport Switcher (`Mobile` / `Tablet` / `Desktop`) & 3-Tier Smart UI Auto-Discovery
4. Built-in `Browser`, Shared Visual Element Inspector, and Inline Comment-to-Chat Attachment

**CRITICAL RULE:** Do NOT trust `session_joint.md` or commit messages blindly. Read the actual implementation lines across `web/` and `app/`, run verification tests, actively hunt for edge-case bugs, and directly patch any defects you uncover.

---

## Comprehensive QA Audit Checklist

### 1. Multi-Tab Bar, Shortcuts & Lifecycle Cleanup
- [ ] Clicking `+` opens the popover with exact items (`Review`, `Browser`, `Terminal`, `Open file`), icons, and `CTRL ALT R/B/T/P` badges.
- [ ] Global shortcuts work reliably without breaking normal typing in chat/editor inputs; `Escape` and outside-click dismiss open popovers.
- [ ] Closing a `Preview` or `Browser` tab (`x` or middle-click) destroys its `<iframe>`, disconnects `ResizeObserver`s, and removes `window` `message` / `keydown` listeners (zero memory leaks).

### 2. `Open file` Tree Explorer & Path Security
- [ ] Expanding 3+ nested folder levels, collapsing parent folders, and re-expanding preserves clean DOM state without duplicate child rows.
- [ ] `Filter files` accurately surfaces nested matches and restores the tree when cleared; `.venv`, `.git`, and `node_modules` never cause UI freezes.
- [ ] **Security Audit**: Backend file tree, file content, and static preview endpoints strictly block `../`, `%2e%2e%2f`, absolute paths (`/etc/passwd`, `C:\Windows`), symlink escapes outside workspace root, and unauthenticated requests. Verify explicit `pytest` cases exist for these vectors.

### 3. Responsive `Preview` Switcher & Smart Auto-Discovery
- [ ] Switching between **Mobile (`390x844`)**, **Tablet (`820x1180`)**, and **Desktop (`100%`)** alters the real `iframe` inner viewport width so CSS `@media` queries trigger authentically.
- [ ] Shrinking the right-hand Workspace Pane narrower than `820px` in **Tablet** mode triggers smooth CSS `transform: scale(...)` auto-fitting with zero horizontal clipping or double scrollbars.
- [ ] 3-Tier Discovery behaves safely: matches CWD-bound running ports accurately, serves valid static HTML entries, NEVER auto-executes `npm`/`python` scripts on untrusted folders without explicit user action, and shows the `"Your build, brought to life."` empty state + working `"Ask agent to set up preview >"` button when no UI is active.

### 4. Element Inspector & Comment-to-Chat Edge Cases
- [ ] **Scaled Coordinate Math (HIGH-RISK BUG CHECK)**: Inspect the exact math in `inspector.js`. When Preview is scaled down (`scaleFactor < 1`) and horizontally centered, do the highlight box, Element Details Card, and Comment Popover align accurately over elements at the bottom-right corner of the iframe (including when the page inside the iframe is scrolled)? Fix any offset/scroll/scale bug!
- [ ] **Capture-Phase Click Suppression**: Verify `click` / `mousedown` / `pointerdown` handlers inside Inspect Mode use capture phase (`true`) with `preventDefault()` and `stopPropagation()` so clicking `<a href>` or `<button type="submit">` NEVER navigates the iframe.
- [ ] **2-Step Touch & Viewport Flipping**: Verify touch pointers (`pointerType === "touch"`) show the Details Card on first tap and Comment Popover on second tap, and floating cards flip inward near all 4 edges of the pane.
- [ ] **Selector Fallback & Chat Payload**: Verify elements lacking `id` or `class` still produce a valid, unique CSS path, and the payload delivered to Agent Chat includes `deviceMode`, `viewportSize`, `selector`, `computedStyles`, `accessibility`, `outerHtmlSnippet`, and `userComment`.
- [ ] **Proxy / SSRF Security (if applicable)**: If any backend helper/proxy route was added for Built-in Browser inspection, verify it requires authentication and strictly blocks non-local / cloud-metadata (`169.254.169.254`) / external SSRF URLs.

### 5. Regression & Repository Gates
- [ ] Existing Chat UI, `Review` tab, and `?mobile=1` responsive layout have zero CSS regressions in `app.css` and `chat.css`.
- [ ] Run `python -m pytest -q` -> 100% pass.
- [ ] Run `python scripts/handoff.py --check` -> exit code `0`, clean `git status` with zero untracked temp logs.

---

## Required QA Output Format
1. **QA Verification Matrix**: Table listing every checklist group, status (`PASS` or `FAIL -> FIXED`), exact `file:line` references inspected, and root-cause notes for any fixes applied.
2. **Scale & Coordinate Math Audit**: Brief verification confirming the exact formula used for scaled/scrolled iframe overlays.
3. **Test Suite Execution Summary**: Exact output of `pytest -q` and `handoff.py --check`.
```
EOF

echo "done"

