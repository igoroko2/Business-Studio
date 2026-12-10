"""Shared upper bound for HTTP request bodies (SEC-04).

Individual endpoints keep their own, smaller limits (webhooks 1 MiB, import 2 MiB,
manual workflow input 32 KiB). This middleware is the backstop for every other route,
including plain JSON CRUD, so an authenticated client cannot make the Raspberry Pi buffer
an arbitrarily large body. It rejects early on ``Content-Length`` and also counts the
bytes of streamed (chunked) bodies as the application reads them.
"""

from __future__ import annotations

import json

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_REQUEST_BODY_BYTES = 4 * 1024 * 1024
_DETAIL = "Treść żądania przekracza limit rozmiaru."


class _BodyTooLarge(HTTPException):
    """An HTTPException so FastAPI's body parsing re-raises it as 413, not 400."""

    def __init__(self) -> None:
        super().__init__(status_code=413, detail=_DETAIL)


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        if max_bytes < 1:
            raise ValueError("Limit treści żądania musi być dodatni.")
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                declared = value.decode("latin-1").strip()
                if not declared.isdigit():
                    await _reject(send, 400, "Nieprawidłowy nagłówek Content-Length.")
                    return
                if int(declared) > self.max_bytes:
                    await _reject(send, 413, _DETAIL)
                    return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if response_started:
                raise
            await _reject(send, 413, _DETAIL)


async def _reject(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
