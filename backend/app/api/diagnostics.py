"""ASGI request timing without reading bodies or exposing actual URL paths."""

from __future__ import annotations

import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import diagnostics

log = logging.getLogger("ai_tracker.diagnostics")
REQUEST_ID_HEADER = "X-Request-ID"
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"})


def route_template(scope: Scope) -> str:
    # FastAPI sets scope['route'] after routing. Unmatched/host-rejected
    # requests deliberately never fall back to the client-controlled path.
    route = scope.get("route")
    return getattr(route, "path", None) or "unmatched"


class RequestDiagnosticsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Never trust a client-supplied ID (log injection, spoofing).
        id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = id
        token = diagnostics.request_id.set(id)
        started = perf_counter()
        status = 0  # No response started (e.g. a disconnected client).
        failed = False

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except BaseException:
            failed = True
            raise
        finally:
            try:
                duration = diagnostics.elapsed_ms(started)
                method = scope.get("method", "")
                log.log(
                    logging.WARNING if failed or status >= 500 or duration >= diagnostics.settings.http_ms else logging.INFO,
                    "http_request request_id=%s method=%s route=%s status=%d duration_ms=%.3f failed=%s",
                    id, method if method in _METHODS else "OTHER", route_template(scope),
                    status, duration, failed,
                )
            finally:
                diagnostics.request_id.reset(token)
