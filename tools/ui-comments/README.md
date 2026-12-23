# ui-comments

Point-and-comment UI inspector that hands element context to **any** AI agent.
Extracted from the preview/browser inspector in this app: hover an element, click it,
write a comment, press **Attach to chat**. The comment (selector, path, text, rect,
computed styles, accessibility info, page URL) lands in a local store that agents read
through an MCP server or a CLI.

Zero dependencies, Node >= 18.

## Pieces

| Piece | What it does |
|---|---|
| `client/ui-comments.js` | Embeddable widget. Floating "Comment UI" button (or `Alt+Shift+C`), hover highlight, click-comment popover, "Attach to chat". POSTs to the bridge; copies JSON to the clipboard if the bridge is down. |
| `src/bridge.mjs` | Localhost HTTP bridge (`127.0.0.1:43117`): serves `/widget.js`, ingests `POST /comments`, lists `GET /comments`, clears `DELETE /comments`. CORS open (localhost dev tool). |
| `src/mcp.mjs` | MCP stdio server with tools `ui_comments_list`, `ui_comments_wait`, `ui_comments_clear`. |
| `bin/ui-comments.mjs` | CLI: `serve`, `mcp`, `list`, `wait`, `clear`, `print`, `snippet`, `install-config`. |

Store: `~/.ui-comments/comments.json` (override with `UI_COMMENTS_STORE`). Port: `UI_COMMENTS_PORT` (default `43117`).

## Install

Copy this folder anywhere (or `npm link` it to get `ui-comments` on PATH), then:

1. **Start the bridge** in one terminal:
   ```bash
   node tools/ui-comments/bin/ui-comments.mjs serve
   ```
2. **Embed the widget** in whatever preview/prototype page the user is looking at (one line, served by the bridge):
   ```html
   <script src="http://127.0.0.1:43117/widget.js"></script>
   ```
3. **Register the MCP server** with your agent:
   ```bash
   node tools/ui-comments/bin/ui-comments.mjs install-config --agent claude   # claude mcp add ...
   node tools/ui-comments/bin/ui-comments.mjs install-config --agent cursor   # mcpServers JSON
   node tools/ui-comments/bin/ui-comments.mjs install-config --agent vscode   # servers JSON
   ```
4. **Agent flow**: user says "I commented on the preview" -> agent calls `ui_comments_wait` (or `ui_comments_list`),
   gets Markdown with the field `selector`/`path` and the user's `comment`, edits the code, then calls
   `ui_comments_clear`.

Anything that cannot speak MCP can use the CLI instead:

```bash
node tools/ui-comments/bin/ui-comments.mjs list            # markdown
node tools/ui-comments/bin/ui-comments.mjs wait --timeout 60
node tools/ui-comments/bin/ui-comments.mjs print           # all pending
node tools/ui-comments/bin/ui-comments.mjs clear
```

## Comment payload

Same shape as the in-app inspector context (`web/js/inspector.js`), so prompts written for
that format keep working. The only rename: the element's HTML `id` is `elementId`, while `id`
is the comment's sequence number.

```json
{
  "id": 1,
  "receivedAt": "2026-12-23T07:33:18.684Z",
  "source": "ui-comments",
  "page": "Demo Shop",
  "url": "http://127.0.0.1:8123/",
  "device": "1280x800",
  "selector": "button.cta:nth-of-type(1)",
  "path": "button.cta",
  "tag": "button",
  "elementId": "",
  "classes": ["cta"],
  "text": "Buy now",
  "rect": { "x": 48, "y": 161.88, "width": 83.13, "height": 35 },
  "styles": { "color": "rgb(255, 255, 255)", "backgroundColor": "rgb(37, 99, 235)", "fontSize": "13.3333px", "fontFamily": "Arial", "padding": "10px 16px" },
  "accessibility": { "name": "", "role": "", "keyboardFocusable": true },
  "comment": "Make this button green and add an icon",
  "capturedAt": "2026-12-23T07:33:18.675Z"
}
```

## Tests

```bash
node --test tests/*.test.mjs
```

## Limits

- The widget inspects the page it is loaded into (not a cross-origin iframe). For an iframe preview,
  load the script inside the iframe document, or inject `http://127.0.0.1:43117/widget.js` there.
- Bridge binds `127.0.0.1` only; it is a local dev tool, not multi-user.
- Comments are stored in memory/JSON file; keep under 500 entries (oldest dropped).
