from typing import Any

import pytest

from apps.api.upload_limits import UploadBodyLimit

MAX = 100
UPLOAD_PATH = "/v1/cases/0b6f7c9e-1111-4222-8333-444455556666/documents"
AUTH = (b"authorization", b"Bearer token")

Message = dict[str, Any]


class InnerApp:
    """Reads the whole body, then answers 201; records every message it saw."""

    def __init__(self) -> None:
        self.received: list[Message] = []
        self.called = False

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.called = True
        while True:
            message = await receive()
            self.received.append(message)
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


class ParsingApp(InnerApp):
    """Like FastAPI: turns any error while reading the body into its own 400."""

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, lambda message: _noop())
        except Exception:
            await send({"type": "http.response.start", "status": 400, "headers": []})
            await send({"type": "http.response.body", "body": b"parse error"})
            return
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def _noop() -> None:
    return None


class Receiver:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = list(chunks)
        self.calls = 0

    async def __call__(self) -> Message:
        self.calls += 1
        if not self.chunks:
            return {"type": "http.disconnect"}
        body = self.chunks.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(self.chunks)}


class Sender:
    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def __call__(self, message: Message) -> None:
        self.messages.append(message)

    @property
    def status(self) -> int:
        (start,) = [m for m in self.messages if m["type"] == "http.response.start"]
        return int(start["status"])

    @property
    def headers(self) -> dict[bytes, bytes]:
        (start,) = [m for m in self.messages if m["type"] == "http.response.start"]
        return dict(start["headers"])


def _scope(
    path: str = UPLOAD_PATH, method: str = "POST", headers: list[tuple[bytes, bytes]] | None = None
) -> dict[str, Any]:
    return {"type": "http", "method": method, "path": path, "headers": headers or []}


async def _run(
    inner: InnerApp, scope: dict[str, Any], chunks: list[bytes]
) -> tuple[Receiver, Sender]:
    receiver, sender = Receiver(chunks), Sender()
    await UploadBodyLimit(inner, max_body_bytes=MAX)(scope, receiver, sender)
    return receiver, sender


@pytest.mark.anyio
async def test_unauthenticated_upload_is_rejected_before_the_body_is_read() -> None:
    inner = InnerApp()
    receiver, sender = await _run(inner, _scope(), [b"x" * 10])
    assert sender.status == 401
    assert sender.headers[b"www-authenticate"] == b"Bearer"
    assert receiver.calls == 0
    assert not inner.called


@pytest.mark.anyio
async def test_oversized_content_length_is_413_without_reading() -> None:
    inner = InnerApp()
    headers = [AUTH, (b"content-length", str(MAX + 1).encode())]
    receiver, sender = await _run(inner, _scope(headers=headers), [b"x" * (MAX + 1)])
    assert sender.status == 413
    assert receiver.calls == 0
    assert not inner.called


@pytest.mark.anyio
async def test_malformed_content_length_is_400() -> None:
    inner = InnerApp()
    headers = [AUTH, (b"content-length", b"lots")]
    receiver, sender = await _run(inner, _scope(headers=headers), [b"x"])
    assert sender.status == 400
    assert receiver.calls == 0


@pytest.mark.anyio
@pytest.mark.parametrize("inner_cls", [InnerApp, ParsingApp])
async def test_chunked_body_over_the_limit_is_413(inner_cls: type[InnerApp]) -> None:
    inner = inner_cls()
    chunks = [b"a" * 60, b"b" * 60, b"c" * 60]
    receiver, sender = await _run(inner, _scope(headers=[AUTH]), chunks)
    assert sender.status == 413
    assert [m["body"] for m in inner.received] == [b"a" * 60]
    assert receiver.calls == 2  # the third chunk is never pulled from the client
    assert b"parse error" not in b"".join(m.get("body", b"") for m in sender.messages)


@pytest.mark.anyio
async def test_body_within_the_limit_reaches_the_app() -> None:
    inner = InnerApp()
    _, sender = await _run(inner, _scope(headers=[AUTH]), [b"a" * 50, b"b" * 50])
    assert sender.status == 201
    assert b"".join(m["body"] for m in inner.received) == b"a" * 50 + b"b" * 50


@pytest.mark.anyio
async def test_other_routes_pass_through() -> None:
    inner = InnerApp()
    chunks = [b"x" * MAX, b"y" * MAX]
    _, sender = await _run(inner, _scope(path="/v1/triage"), chunks)
    assert sender.status == 201
    assert b"".join(m["body"] for m in inner.received) == b"x" * MAX + b"y" * MAX

    get_inner = InnerApp()
    _, sender = await _run(get_inner, _scope(method="GET"), [b""])
    assert sender.status == 201
