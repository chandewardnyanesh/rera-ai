"""Refuse unauthenticated or oversized document uploads before the body is buffered.

FastAPI parses a multipart form (and Starlette spools file parts to a temporary
file, with no size cap) *before* any dependency runs, so neither the bearer-token
check nor the route's own size limit can stop a client from streaming gigabytes
to disk. This middleware runs first, for document-upload requests only:

- no ``Authorization`` header: 401, without reading the body;
- a ``Content-Length`` above the limit: 413, without reading the body
  (a malformed one: 400);
- otherwise the body is counted as it arrives, and the moment the running total
  passes the limit the app stops receiving bytes and the client gets a 413.
  This covers chunked bodies that declare no length.

A reverse proxy (Caddy ``request_body { max_size 26MB }``) is the first line of
defence; this is the backstop for when the app is reached some other way. It
does not validate the token: an invalid one still reaches the route and gets
its 401 there, after a body bounded by this limit.
"""

import json
import re
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_UPLOAD_PATH = re.compile(r"^/v1/cases/[^/]+/documents/?$")


class _BodyTooLarge(Exception):
    """Raised from the wrapped ``receive`` once the body passes the limit."""


async def _respond(
    send: Send, status: int, detail: str, extra_headers: tuple[tuple[bytes, bytes], ...] = ()
) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
                *extra_headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class UploadBodyLimit:
    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not _UPLOAD_PATH.match(scope["path"])
        ):
            await self.app(scope, receive, send)
            return

        headers = {name.lower(): value for name, value in scope["headers"]}
        if b"authorization" not in headers:
            await _respond(send, 401, "Please sign in.", ((b"www-authenticate", b"Bearer"),))
            return
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                length = int(declared)
            except ValueError:
                length = -1
            if length < 0:
                await _respond(send, 400, "Invalid Content-Length header.")
                return
            if length > self.max_body_bytes:
                await _respond(send, 413, "This file is too large.")
                return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            if exceeded:
                raise _BodyTooLarge
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    # The chunk that crossed the limit is never handed to the app.
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if exceeded and not response_started:
                # FastAPI converts errors raised while parsing the form into its
                # own 400; drop whatever the app answers and send the 413 below.
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except Exception:
            if not exceeded or response_started:
                raise
        if exceeded and not response_started:
            await _respond(send, 413, "This file is too large.")
