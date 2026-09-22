import socket
import socketserver
import struct
import threading
import time
from collections.abc import Iterator

import pytest

from packages.core.storage.scanner import ClamdScanner, ScanError, ScanResult, ScanTooLarge

EICAR_MARKER = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("client closed early")
        data += chunk
    return data


class FakeClamd(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(5)
        command = b""
        while not command.endswith(b"\0"):
            command += _recv_exact(self.request, 1)
        payload = bytearray()
        while True:
            (size,) = struct.unpack("!L", _recv_exact(self.request, 4))
            if size == 0:
                break
            payload += _recv_exact(self.request, size)
        server = self.server
        server.commands.append(command)  # type: ignore[attr-defined]
        server.payloads.append(bytes(payload))  # type: ignore[attr-defined]
        if payload == b"TRICKLE":
            try:
                for _ in range(50):
                    self.request.sendall(b"x")
                    time.sleep(0.2)
            except OSError:
                pass
            return
        if payload == b"FLOOD":
            self.request.sendall(b"x" * 10_000 + b"\0")
            return
        if payload == b"WEIRD-OK":
            self.request.sendall(b"stream: Heuristics.Something OK\0")
            return
        if payload == b"TRIGGER-ERROR":
            reply = b"INSTREAM size limit exceeded. ERROR\0"
        elif EICAR_MARKER in payload:
            reply = b"stream: Eicar-Test-Signature FOUND\0"
        else:
            reply = b"stream: OK\0"
        self.request.sendall(reply)


@pytest.fixture
def clamd() -> Iterator[socketserver.ThreadingTCPServer]:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeClamd)
    server.commands = []  # type: ignore[attr-defined]
    server.payloads = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _scanner(server: socketserver.ThreadingTCPServer, **kwargs: int) -> ClamdScanner:
    host, port = server.server_address[:2]
    return ClamdScanner(host=str(host), port=int(port), **kwargs)


def test_clean_data_is_reported_clean(clamd: socketserver.ThreadingTCPServer) -> None:
    assert _scanner(clamd).scan(b"%PDF-1.7 agreement") == ScanResult(
        clean=True, signature=None, scanner="clamd"
    )
    assert clamd.commands == [b"zINSTREAM\0"]  # type: ignore[attr-defined]


def test_infected_data_names_the_signature(clamd: socketserver.ThreadingTCPServer) -> None:
    result = _scanner(clamd).scan(b"X5O!P%@AP " + EICAR_MARKER)
    assert result == ScanResult(clean=False, signature="Eicar-Test-Signature", scanner="clamd")


def test_data_is_streamed_in_chunks_and_reassembled(
    clamd: socketserver.ThreadingTCPServer,
) -> None:
    data = bytes(range(256)) * 10
    _scanner(clamd, chunk_size=7).scan(data)
    assert clamd.payloads == [data]  # type: ignore[attr-defined]


def test_empty_data_is_scanned(clamd: socketserver.ThreadingTCPServer) -> None:
    assert _scanner(clamd).scan(b"").clean is True


def test_error_reply_raises(clamd: socketserver.ThreadingTCPServer) -> None:
    with pytest.raises(ScanTooLarge, match="size limit"):
        _scanner(clamd).scan(b"TRIGGER-ERROR")


def test_unreachable_daemon_raises() -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(ScanError, match="unreachable"):
        ClamdScanner(host="127.0.0.1", port=port, timeout=1.0).scan(b"data")


def test_reply_that_merely_ends_in_ok_is_an_error(
    clamd: socketserver.ThreadingTCPServer,
) -> None:
    with pytest.raises(ScanError, match="virus scanner error"):
        _scanner(clamd).scan(b"WEIRD-OK")


def test_overlong_reply_is_an_error(clamd: socketserver.ThreadingTCPServer) -> None:
    with pytest.raises(ScanError, match="too long"):
        _scanner(clamd).scan(b"FLOOD")


def test_a_trickling_daemon_is_bounded_by_the_total_deadline(
    clamd: socketserver.ThreadingTCPServer,
) -> None:
    host, port = clamd.server_address[:2]
    scanner = ClamdScanner(host=str(host), port=int(port), timeout=5.0, total_timeout=1.0)
    started = time.monotonic()
    with pytest.raises(ScanError, match="time limit"):
        scanner.scan(b"TRICKLE")
    assert time.monotonic() - started < 3.0
