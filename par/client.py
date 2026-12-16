"""Stdlib HTTP + SSE client for the Personal Agent Shared API."""
from __future__ import annotations

import codecs
from dataclasses import dataclass
import json
import threading
import time
from typing import Any, Callable, Dict, Iterator, Optional
import urllib.error
import urllib.parse
import urllib.request


class ParAPIError(RuntimeError):
    """Raised when a Shared API request fails."""

    def __init__(
        self,
        message: str,
        status: Optional[int] = None,
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail

    @property
    def is_busy(self) -> bool:
        return (
            self.status == 409
            and isinstance(self.detail, dict)
            and self.detail.get("code") == "session_busy"
        )

    @property
    def active_turn(self) -> Optional[Dict[str, Any]]:
        if isinstance(self.detail, dict):
            turn = self.detail.get("active_turn")
            if isinstance(turn, dict):
                return turn
        return None


_RETRYABLE_CLIENT_STATUSES = frozenset({408, 429})


def is_fatal_status(status: Optional[int]) -> bool:
    """True for client-error statuses that retrying the same request cannot fix."""
    if status is None:
        return False
    return 400 <= status < 500 and status not in _RETRYABLE_CLIENT_STATUSES


@dataclass(frozen=True)
class SSEFrame:
    event: str
    data: Any
    event_id: Optional[int] = None


def _parse_json(raw: str) -> Any:
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _detail_message(status: int, detail: Any, raw: str) -> str:
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("detail") or raw
        return f"HTTP {status}: {message}"
    if detail:
        return f"HTTP {status}: {detail}"
    return f"HTTP {status}: {raw}"


class ParClient:
    """Thin HTTP/SSE client speaking only to `/api/shared/*`."""

    def __init__(self, base_url: str, token: str = "", timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    def request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self._headers(
            {"Content-Type": "application/json"} if body is not None else None
        )
        req = urllib.request.Request(
            url, data=data, headers=headers, method=method.upper()
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return _parse_json(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace").strip()
            parsed = _parse_json(raw)
            detail = parsed.get("detail") if isinstance(parsed, dict) else parsed
            raise ParAPIError(
                _detail_message(exc.code, detail, raw),
                status=exc.code,
                detail=detail,
            ) from exc
        except urllib.error.URLError as exc:
            raise ParAPIError(
                f"Connection failed ({self.base_url}): {exc.reason}"
            ) from exc
        except (OSError, TimeoutError) as exc:
            raise ParAPIError(f"Connection failed ({self.base_url}): {exc}") from exc

    def get(self, path: str, timeout: Optional[float] = None) -> Any:
        return self.request("GET", path, timeout=timeout)

    def post(
        self,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        return self.request("POST", path, body=body or {}, timeout=timeout)

    # -- Session helpers -------------------------------------------------

    def status(self) -> Dict[str, Any]:
        return self.get("/api/shared/status")

    def list_sessions(self) -> Dict[str, Any]:
        return self.get("/api/shared/sessions")

    def get_session(self, session_id: str) -> Dict[str, Any]:
        return self.get(f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}")

    def create_session(
        self, session_id: Optional[str] = None, model: Optional[str] = None
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {}
        if session_id:
            body["session_id"] = session_id
        if model:
            body["model"] = model
        return self.post("/api/shared/sessions", body)

    def update_session(self, session_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        path = f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}"
        return self.request("PATCH", path, payload)

    def delete_session(self, session_id: str) -> Dict[str, Any]:
        path = f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}"
        return self.request("DELETE", path)

    def post_message(self, session_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        path = f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}/messages"
        return self.post(path, payload)

    def cancel(self, session_id: str) -> Dict[str, Any]:
        path = f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}/cancel"
        return self.post(path, {})

    def resolve_approval(
        self,
        session_id: str,
        approval_run_id: str,
        approved: bool,
        reason: Optional[str] = None,
        client_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        path = (
            f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}"
            f"/approvals/{urllib.parse.quote(approval_run_id, safe='')}"
        )
        return self.post(
            path,
            {"approved": approved, "reason": reason, "client_id": client_id},
        )

    # -- SSE -------------------------------------------------------------

    def open_event_stream(
        self,
        session_id: str,
        after: Optional[int] = None,
        read_timeout: float = 25.0,
    ) -> urllib.response.addinfourl:
        query: Dict[str, Any] = {"follow": "true"}
        if after is not None:
            query["after"] = after
        path = (
            f"/api/shared/sessions/{urllib.parse.quote(session_id, safe='')}"
            f"/events?{urllib.parse.urlencode(query)}"
        )
        headers = self._headers({"Accept": "text/event-stream"})
        if after is not None:
            headers["Last-Event-ID"] = str(after)
        req = urllib.request.Request(
            f"{self.base_url}{path}", headers=headers, method="GET"
        )
        try:
            return urllib.request.urlopen(req, timeout=read_timeout)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace").strip()
            parsed = _parse_json(raw)
            detail = parsed.get("detail") if isinstance(parsed, dict) else parsed
            raise ParAPIError(
                _detail_message(exc.code, detail, raw),
                status=exc.code,
                detail=detail,
            ) from exc
        except urllib.error.URLError as exc:
            raise ParAPIError(
                f"Connection failed ({self.base_url}): {exc.reason}"
            ) from exc
        except (OSError, TimeoutError) as exc:
            raise ParAPIError(f"Connection failed ({self.base_url}): {exc}") from exc

    def iter_sse(
        self,
        session_id: str,
        after: Optional[int] = None,
        stop_event: Optional[threading.Event] = None,
        read_timeout: float = 25.0,
    ) -> Iterator[SSEFrame]:
        """Yield parsed SSE frames from one connection (UTF-8 incremental decode)."""
        response = self.open_event_stream(session_id, after=after, read_timeout=read_timeout)
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        buffer = ""
        frame_event = "message"
        frame_data: list[str] = []
        frame_id: Optional[int] = None
        # read1 returns as soon as bytes arrive; read(1024) on a chunked HTTP
        # response waits until 1024 bytes are buffered, which stalls SSE.
        read_chunk = getattr(response, "read1", None) or response.read
        try:
            while True:
                if stop_event is not None and stop_event.is_set():
                    break
                chunk = read_chunk(1024)
                if not chunk:
                    buffer += decoder.decode(b"", final=True)
                    break
                buffer += decoder.decode(chunk)
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.rstrip("\r")
                    if line == "":
                        if frame_data:
                            raw = "\n".join(frame_data)
                            yield SSEFrame(
                                event=frame_event,
                                data=_parse_json(raw),
                                event_id=frame_id,
                            )
                        frame_event = "message"
                        frame_data = []
                        frame_id = None
                        continue
                    if line.startswith(":"):
                        continue
                    field, _, value = line.partition(":")
                    if value.startswith(" "):
                        value = value[1:]
                    if field == "event":
                        frame_event = value or "message"
                    elif field == "data":
                        frame_data.append(value)
                    elif field == "id":
                        try:
                            frame_id = int(value)
                        except ValueError:
                            frame_id = None
                    # `retry` is accepted and ignored; reconnect backoff is local.
            if frame_data and not (stop_event is not None and stop_event.is_set()):
                raw = "\n".join(frame_data)
                yield SSEFrame(event=frame_event, data=_parse_json(raw), event_id=frame_id)
        finally:
            try:
                response.close()
            except Exception:
                pass

    def watch_session(
        self,
        session_id: str,
        after: Optional[int],
        on_event: Callable[[Dict[str, Any]], None],
        on_state: Optional[Callable[[str, Optional[str]], None]] = None,
        stop_event: Optional[threading.Event] = None,
        max_backoff: float = 5.0,
    ) -> None:
        """Follow a session event stream with replay + reconnect until stopped."""
        last_event_id = after
        backoff = 0.5

        def _state(kind: str, message: Optional[str] = None) -> None:
            if on_state is not None:
                on_state(kind, message)

        while not (stop_event is not None and stop_event.is_set()):
            try:
                _state("connecting")
                connected = False
                for frame in self.iter_sse(
                    session_id, after=last_event_id, stop_event=stop_event
                ):
                    if stop_event is not None and stop_event.is_set():
                        return
                    if frame.event in ("end", "ready", "message", "ping"):
                        if frame.event == "end":
                            break
                        continue
                    if not isinstance(frame.data, dict):
                        continue
                    if not connected:
                        connected = True
                        backoff = 0.5
                        _state("connected")
                    if frame.event_id is not None:
                        last_event_id = frame.event_id
                    on_event(frame.data)
                if stop_event is not None and stop_event.is_set():
                    return
                _state("reconnecting", "stream closed")
            except ParAPIError as exc:
                if stop_event is not None and stop_event.is_set():
                    return
                if is_fatal_status(exc.status):
                    _state("error", str(exc))
                    return
                _state("reconnecting", str(exc))
            except Exception as exc:  # network errors, timeouts, resets
                if stop_event is not None and stop_event.is_set():
                    return
                _state("reconnecting", str(exc))
            wait_until = time.monotonic() + backoff
            while time.monotonic() < wait_until:
                if stop_event is not None and stop_event.is_set():
                    return
                time.sleep(0.1)
            backoff = min(backoff * 2, max_backoff)
