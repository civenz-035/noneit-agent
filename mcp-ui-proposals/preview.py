"""Local preview web page + tiny HTTP server for UI proposals (stdlib only)."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Callable, Dict, Optional

from proposals import ProposalStore, apply_variant


PAGE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>UI Proposals Preview</title>
<style>
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
         background: #f5f5f4; color: #1c1917; height: 100dvh; display: flex; flex-direction: column; }
  header { padding: 12px 16px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
           background: #fff; border-bottom: 1px solid #e7e5e4; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  .target { font-size: 12px; color: #78716c; font-family: ui-monospace, monospace; }
  .tabs { display: flex; gap: 6px; flex-wrap: wrap; padding: 10px 16px 0; }
  .tab { border: 1px solid #d6d3d1; background: #fff; border-radius: 8px; padding: 6px 12px;
         font: inherit; font-size: 13px; cursor: pointer; }
  .tab[aria-selected="true"] { border-color: #1c1917; background: #1c1917; color: #fff; }
  .desc { padding: 8px 16px; font-size: 13px; color: #57534e; }
  .frame-wrap { flex: 1; min-height: 0; margin: 0 16px; border: 1px solid #e7e5e4;
                border-radius: 10px; overflow: hidden; background: #fff; }
  iframe { width: 100%; height: 100%; border: 0; }
  footer { padding: 12px 16px; display: flex; gap: 10px; align-items: center; justify-content: flex-end; }
  #status { margin-right: auto; font-size: 13px; color: #57534e; }
  #confirm-btn { border: 0; border-radius: 8px; background: #16a34a; color: #fff;
                 padding: 9px 18px; font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; }
  #confirm-btn:disabled { opacity: .5; cursor: default; }
  .empty { margin: auto; text-align: center; color: #78716c; font-size: 14px; padding: 24px; }
  body.waiting .tabs, body.waiting .desc, body.waiting .frame-wrap, body.waiting footer { display: none; }
  body:not(.waiting) .empty { display: none; }
</style>
</head>
<body class="waiting">
<header>
  <h1>UI Proposals Preview</h1>
  <span class="target" id="target"></span>
</header>
<div class="empty">Waiting for the agent to propose UI variants…</div>
<div class="tabs" id="tabs" role="tablist"></div>
<div class="desc" id="desc"></div>
<div class="frame-wrap"><iframe id="frame" sandbox="allow-scripts" title="Variant preview"></iframe></div>
<footer>
  <span id="status"></span>
  <button id="confirm-btn" type="button">Confirm &amp; Apply</button>
</footer>
<script>
(function () {
  var proposal = null;
  var selected = null;
  var busy = false;

  function el(id) { return document.getElementById(id); }

  function render() {
    var body = document.body;
    if (!proposal || !proposal.variants || !proposal.variants.length) {
      body.classList.add('waiting');
      el('target').textContent = '';
      return;
    }
    body.classList.remove('waiting');
    el('target').textContent = proposal.target_file_path || '';
    if (!proposal.variants.some(function (v) { return v.id === selected; })) {
      selected = proposal.variants[0].id;
    }
    var tabs = el('tabs');
    tabs.innerHTML = '';
    proposal.variants.forEach(function (v) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'tab';
      b.textContent = v.title || v.id;
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-selected', String(v.id === selected));
      b.addEventListener('click', function () { selected = v.id; render(); });
      tabs.appendChild(b);
    });
    var current = proposal.variants.filter(function (v) { return v.id === selected; })[0];
    el('desc').textContent = current.description || '';
    var frame = el('frame');
    var doc = current.code_content || '';
    if (frame.getAttribute('data-doc') !== doc) {
      frame.setAttribute('data-doc', doc);
      frame.srcdoc = doc;
    }
  }

  function poll() {
    fetch('/proposal', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var same = (data && proposal && data.proposal_id === proposal.proposal_id);
        if (!same) {
          if (proposal && !data) el('status').textContent = '';
          proposal = data;
          render();
        }
      })
      .catch(function () {})
      .then(function () { setTimeout(poll, 1500); });
  }

  el('confirm-btn').addEventListener('click', function () {
    if (!proposal || !selected || busy) return;
    busy = true;
    el('confirm-btn').disabled = true;
    el('status').textContent = 'Applying…';
    fetch('/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ variant_id: selected, target_file_path: proposal.target_file_path })
    })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        if (res.ok) {
          el('status').textContent = 'Applied to ' + res.data.target_file +
            (res.data.backup_path ? ' (backup: ' + res.data.backup_path + ')' : '');
          proposal = null;
          render();
        } else {
          el('status').textContent = 'Error: ' + (res.data.detail || 'apply failed');
        }
      })
      .catch(function (e) { el('status').textContent = 'Error: ' + e; })
      .then(function () { busy = false; el('confirm-btn').disabled = false; });
  });

  poll();
})();
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "UIProposalsPreview/1.0"

    def log_message(self, fmt: str, *args: object) -> None:  # keep stdio clean
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send(200, PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/proposal":
            self._json(200, self.server.store.get_proposal())  # type: ignore[attr-defined]
        else:
            self._json(404, {"detail": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/confirm", "/clear"):
            self._json(404, {"detail": "Not found"})
            return
        if path == "/clear":
            self.server.store.clear_proposal()  # type: ignore[attr-defined]
            self._json(200, {"status": "success"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except ValueError:
            self._json(400, {"detail": "Invalid JSON body"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"detail": "JSON object body required"})
            return
        try:
            result = apply_variant(
                self.server.store,  # type: ignore[attr-defined]
                self.server.workspace_root,  # type: ignore[attr-defined]
                self.server.prompts_dir,  # type: ignore[attr-defined]
                str(payload.get("variant_id") or ""),
                payload.get("target_file_path"),
            )
        except ValueError as exc:
            self._json(400, {"detail": str(exc)})
        except PermissionError as exc:
            self._json(403, {"detail": str(exc)})
        except LookupError as exc:
            self._json(404, {"detail": str(exc)})
        except OSError as exc:
            self._json(500, {"detail": f"Write failed: {exc}"})
        else:
            self._json(200, result)


class PreviewServer:
    """Background localhost HTTP server serving the proposal preview page."""

    def __init__(
        self,
        store: ProposalStore,
        workspace_root: object,
        prompts_dir: object,
        host: str = "127.0.0.1",
        port: int = 8765,
        on_confirm: Optional[Callable[..., Dict[str, object]]] = None,
    ) -> None:
        self.store = store
        self.workspace_root = workspace_root
        self.prompts_dir = prompts_dir
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None

    def start(self) -> str:
        if self._httpd is not None:
            return self.url
        try:
            httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        except OSError:
            if self.port == 0:
                raise
            httpd = ThreadingHTTPServer((self.host, 0), _Handler)
        httpd.store = self.store  # type: ignore[attr-defined]
        httpd.workspace_root = self.workspace_root  # type: ignore[attr-defined]
        httpd.prompts_dir = self.prompts_dir  # type: ignore[attr-defined]
        httpd.daemon_threads = True
        self._httpd = httpd
        self.port = httpd.server_address[1]
        thread = Thread(target=httpd.serve_forever, name="ui-proposals-preview", daemon=True)
        thread.start()
        return self.url

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
