"""HTTP and SSE client for the shared runtime API."""
from __future__ import annotations

import json
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import (
    Any,
    Callable,
)
from urllib.parse import quote

import httpx
from typing_extensions import Self

from par.workspace_api import WorkspaceApiMixin

API_PREFIX = "/api/shared"
AUTH_HINTS = {
    401: ("The server rejected the token. Check PAR_API_TOKEN or --token.", "unauthorized"),
    403: ("This token is not allowed to do that (read-only token?).", "forbidden"),
}


class ApiError(RuntimeError):
    """HTTP, network, or SSE API failure with a CLI-friendly message."""

    def __init__(self, message: str, status: int = 0, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code

    def __str__(self) -> str:
        return self.message


def _describe_detail(detail: Any) -> tuple[str | None, str | None]:
    if isinstance(detail, str) and detail.strip():
        return detail.strip(), None
    if isinstance(detail, list) and detail:
        first = detail[0]
        if isinstance(first, dict) and first.get("msg"):
            return str(first["msg"]), None
    if isinstance(detail, dict):
        message = detail.get("message")
        code = detail.get("code")
        if isinstance(message, str) and message.strip():
            return message.strip(), str(code) if code else None
        if isinstance(detail.get("detail"), str):
            return str(detail["detail"]), str(code) if code else None
    return None, None


RETRYABLE_CLIENT_STATUSES = frozenset({408, 429})


def is_retryable_status(status: int) -> bool:
    """Return True for transient/network failures that are worth retrying."""
    if status == 0:
        return True
    if status in RETRYABLE_CLIENT_STATUSES:
        return True
    return status >= 500


def api_error_from_response(status: int, body_text: str) -> ApiError:
    message = f"Server error ({status})"
    code: str | None = None
    if body_text:
        try:
            body = json.loads(body_text)
        except ValueError:
            body = None
        if isinstance(body, dict):
            described, found_code = _describe_detail(body.get("detail"))
            if described:
                message = described
                code = found_code
        elif body_text.strip():
            message = body_text.strip()[:400]
    if status in AUTH_HINTS:
        hint, hint_code = AUTH_HINTS[status]
        return ApiError(hint, status, hint_code)
    return ApiError(message, status, code)


def parse_sse_frame(raw: str) -> dict[str, Any] | None:
    """Parse one SSE frame (lines separated by newlines) into an envelope."""
    event = "message"
    frame_id: str | None = None
    data_lines: list[str] = []
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line or line.startswith(":"):
            continue
        if ":" in line:
            field, value = line.split(":", 1)
            value = value.removeprefix(" ")
        else:
            field, value = line, ""
        if field == "event":
            event = value or "message"
        elif field == "id":
            frame_id = value
        elif field == "data":
            data_lines.append(value)
    if not data_lines and event == "message":
        return None
    raw_data = "\n".join(data_lines)
    payload: Any
    if raw_data:
        try:
            payload = json.loads(raw_data)
        except ValueError:
            payload = raw_data
    else:
        payload = {}
    if isinstance(payload, dict):
        result = dict(payload)
        if event != "message" or "event" not in result:
            result["event"] = event
        if frame_id is not None and "event_id" not in result and "id" not in result:
            try:
                result["event_id"] = int(frame_id)
            except ValueError:
                result["id"] = frame_id
        return result
    return {"event": event, "id": frame_id, "data": payload}


def parse_sse_text(text: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    buffer: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line == "":
            if buffer:
                frame = parse_sse_frame("\n".join(buffer))
                if frame is not None:
                    frames.append(frame)
                buffer = []
            continue
        buffer.append(line)
    if buffer:
        frame = parse_sse_frame("\n".join(buffer))
        if frame is not None:
            frames.append(frame)
    return frames


def parse_sse_lines(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    buffer: list[str] = []
    for raw in lines:
        line = str(raw).rstrip("\r\n")
        if line == "":
            if buffer:
                frame = parse_sse_frame("\n".join(buffer))
                buffer = []
                if frame is not None:
                    yield frame
            continue
        buffer.append(line)
    if buffer:
        frame = parse_sse_frame("\n".join(buffer))
        if frame is not None:
            yield frame


class ParClient(WorkspaceApiMixin):
    """Thin synchronous client over the shared session API."""

    def __init__(
        self,
        base_url: str,
        token: str = "",
        *,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token or ""
        self.timeout = timeout
        self._owns_client = client is None
        if client is None:
            kwargs: dict[str, Any] = {"timeout": timeout}
            if transport is not None:
                kwargs["transport"] = transport
            self._client = httpx.Client(**kwargs)
        else:
            self._client = client

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ---------------------------------------------------------------- request
    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return self.base_url + path

    def _headers(self, accept: str = "application/json", extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": accept}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    def _network_error(self, exc: Exception) -> ApiError:
        return ApiError(
            f"Cannot reach the server at {self.base_url}. Check the address and your connection.",
            0,
            "network",
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: Mapping[str, Any] | None = None,
        data: Mapping[str, Any] | None = None,
        files: Sequence[tuple] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        url = self._url(path)
        request_headers = self._headers(extra=headers)
        if json_body is not None:
            request_headers["Content-Type"] = "application/json"
        try:
            response = self._client.request(
                method,
                url,
                headers=request_headers,
                json=json_body,
                params=params,
                data=data,
                files=files,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code >= 400:
            raise api_error_from_response(response.status_code, response.text)
        if response.status_code == 204:
            return None
        text = response.text
        if not text:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ApiError("Server returned invalid JSON", response.status_code, "invalid_json") from exc

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _session_path(session_id: str) -> str:
        return f"{API_PREFIX}/sessions/{quote(str(session_id), safe='')}"

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/api/health") or {}

    def status(self) -> dict[str, Any]:
        return self.request("GET", f"{API_PREFIX}/status") or {}

    def list_sessions(self) -> list[dict[str, Any]]:
        body = self.request("GET", f"{API_PREFIX}/sessions") or {}
        sessions = body.get("sessions") if isinstance(body, dict) else body
        return list(sessions or [])

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self.request("GET", self._session_path(session_id)) or {}

    def create_session(
        self,
        session_id: str | None = None,
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if session_id:
            body["session_id"] = session_id
        if model:
            body["model"] = model
        return self.request("POST", f"{API_PREFIX}/sessions", json_body=body) or {}

    def patch_session(self, session_id: str, **fields: Any) -> dict[str, Any]:
        body = {key: value for key, value in fields.items() if value is not None or key == "model"}
        return self.request("PATCH", self._session_path(session_id), json_body=body) or {}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        return self.request("DELETE", self._session_path(session_id)) or {}

    def get_costs(self, limit: int = 10) -> dict[str, Any]:
        params = {"limit": limit}
        return self.request("GET", "/api/agent/costs", params=params) or {}

    def list_models(self, base_url: str | None = None) -> list[dict[str, Any]]:
        target = (base_url or self.base_url).rstrip("/")
        body = self.request("GET", f"{target}/models") or {}
        models = body.get("data") if isinstance(body, dict) else body
        return list(models or [])

    def get_workspace(
        self,
        session_id: str | None = None,
        target: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if target:
            params["target"] = target
        if session_id:
            params["session_id"] = session_id
        return self.request("GET", "/api/agent/workspace", params=params) or {}

    def submit_message(
        self,
        session_id: str,
        prompt: str,
        *,
        model: str | None = None,
        attachment_ids: Sequence[str] | None = None,
        message_id: str | None = None,
        client_id: str = "par-cli",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "prompt": prompt,
            "client_id": client_id,
        }
        if model:
            body["model"] = model
        if attachment_ids:
            body["attachment_ids"] = list(attachment_ids)
        if message_id:
            body["message_id"] = message_id
        return self.request(
            "POST",
            f"{self._session_path(session_id)}/messages",
            json_body=body,
        ) or {}

    def cancel_session(self, session_id: str) -> dict[str, Any]:
        return self.request("POST", f"{self._session_path(session_id)}/cancel") or {}

    def resolve_approval(
        self,
        session_id: str,
        run_id: str,
        approved: bool,
        *,
        reason: str | None = None,
        client_id: str = "par-cli",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"approved": bool(approved), "client_id": client_id}
        if reason:
            body["reason"] = reason
        path = f"{self._session_path(session_id)}/approvals/{quote(str(run_id), safe='')}"
        return self.request("POST", path, json_body=body) or {}

    def list_commands(self) -> list[dict[str, Any]]:
        body = self.request("GET", "/api/commands") or {}
        if isinstance(body, dict):
            commands = body.get("commands") or body.get("items") or []
            return list(commands)
        return list(body)

    def upload_attachments(self, session_id: str, paths: Sequence[Path]) -> dict[str, Any]:
        files: list[tuple] = []
        for path in paths:
            file_path = Path(path)
            data = file_path.read_bytes()
            files.append(
                (
                    "files",
                    (
                        file_path.name,
                        data,
                        "application/octet-stream",
                    ),
                )
            )
        return self.request(
            "POST",
            "/api/attachments",
            data={"session_id": session_id},
            files=files,
        ) or {}

    # -------------------------------------------------------------------- SSE
    def iter_events(
        self,
        session_id: str,
        *,
        after: int | None = None,
        last_event_id: int | None = None,
        follow: bool = True,
        reconnect: bool = True,
        max_retries: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
        backoff_base: float = 0.5,
        max_backoff: float = 5.0,
        on_status: Callable[[str], None] | None = None,
        stop_event: Any = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield SSE envelopes, reconnecting with Last-Event-ID as needed."""
        cursor: int | None
        if after is not None:
            cursor = int(after)
        elif last_event_id is not None:
            cursor = int(last_event_id)
        else:
            cursor = None
        failures = 0
        url = self._url(f"{self._session_path(session_id)}/events")

        def notify(state: str) -> None:
            if on_status is not None:
                try:
                    on_status(state)
                except Exception:  # noqa: BLE001 - status callbacks must not break the stream
                    return

        def stopped() -> bool:
            if stop_event is None:
                return False
            try:
                if hasattr(stop_event, "is_set"):
                    return bool(stop_event.is_set())
                return bool(stop_event())
            except Exception:  # noqa: BLE001 - stop callbacks are caller-supplied
                return False

        while not stopped():
            headers = self._headers(accept="text/event-stream")
            params: dict[str, Any] = {"follow": "true" if follow else "false"}
            if cursor is not None:
                params["after"] = cursor
                headers["Last-Event-ID"] = str(cursor)
            retry_error: ApiError | None = None
            try:
                with self._client.stream(
                    "GET",
                    url,
                    headers=headers,
                    params=params,
                    timeout=None if follow else self.timeout,
                ) as response:
                    if response.status_code >= 400:
                        body = response.read().decode("utf-8", errors="replace")
                        retry_error = api_error_from_response(response.status_code, body)
                    else:
                        failures = 0
                        notify("connected")
                        for frame in parse_sse_lines(response.iter_lines()):
                            if stopped():
                                return
                            frame_id = frame.get("event_id", frame.get("id"))
                            if frame_id is not None:
                                try:
                                    cursor = int(frame_id)
                                except (TypeError, ValueError):
                                    pass
                            event_name = str(frame.get("event") or "message")
                            if event_name == "end":
                                return
                            yield frame
                        if not follow:
                            return
                        retry_error = ApiError("Event stream closed", 0, "reconnecting")
            except ApiError as exc:
                retry_error = exc
            except httpx.HTTPError as exc:
                retry_error = self._network_error(exc)

            if retry_error is None:
                return
            if not reconnect or not is_retryable_status(retry_error.status):
                raise retry_error
            if max_retries is not None and failures >= max_retries:
                raise retry_error
            failures += 1
            notify("reconnecting")
            delay = min(max_backoff, backoff_base * (2 ** (failures - 1)))
            sleep(delay)

    stream_events = iter_events
