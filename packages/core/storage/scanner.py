import socket
import struct
import time
from dataclasses import dataclass
from typing import Protocol

from packages.core.settings import Settings

MAX_REPLY_BYTES = 4096


class ScanError(Exception):
    """The scan could not be completed. Treat the file as unsafe."""


class ScanTooLarge(ScanError):
    """The scanner refused the file because it exceeded its own size limit."""


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    signature: str | None
    scanner: str


class Scanner(Protocol):
    def scan(self, data: bytes) -> ScanResult: ...


class ClamdScanner:
    """Client for ClamAV's clamd INSTREAM command."""

    name = "clamd"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        timeout: float = 30.0,
        total_timeout: float = 120.0,
        chunk_size: int = 64 * 1024,
    ) -> None:
        """`timeout` bounds each socket operation; `total_timeout` bounds the whole scan."""
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if timeout <= 0 or total_timeout <= 0:
            raise ValueError("timeouts must be positive")
        self._address = (host, port)
        self._timeout = timeout
        self._total_timeout = total_timeout
        self._chunk_size = chunk_size

    @classmethod
    def from_settings(cls, settings: Settings) -> "ClamdScanner":
        return cls(host=settings.clamd_host, port=settings.clamd_port)

    def scan(self, data: bytes) -> ScanResult:
        deadline = time.monotonic() + self._total_timeout
        try:
            with socket.create_connection(self._address, timeout=self._remaining(deadline)) as sock:
                self._send(sock, b"zINSTREAM\0", deadline)
                for start in range(0, len(data), self._chunk_size):
                    chunk = data[start : start + self._chunk_size]
                    self._send(sock, struct.pack("!L", len(chunk)) + chunk, deadline)
                self._send(sock, struct.pack("!L", 0), deadline)
                reply = self._read_reply(sock, deadline)
        except TimeoutError as err:
            raise ScanError("virus scan exceeded its time limit") from err
        except OSError as err:
            raise ScanError(f"virus scanner unreachable: {err}") from err
        return self._parse(reply)

    def _remaining(self, deadline: float) -> float:
        """Time allowed for the next socket operation, never beyond the scan deadline."""
        left = deadline - time.monotonic()
        if left <= 0:
            raise ScanError("virus scan exceeded its time limit")
        return min(self._timeout, left)

    def _send(self, sock: socket.socket, payload: bytes, deadline: float) -> None:
        sock.settimeout(self._remaining(deadline))
        sock.sendall(payload)

    def _read_reply(self, sock: socket.socket, deadline: float) -> str:
        buffer = b""
        while not buffer.endswith(b"\0"):
            sock.settimeout(self._remaining(deadline))
            chunk = sock.recv(4096)
            if not chunk:
                break
            buffer += chunk
            if len(buffer) > MAX_REPLY_BYTES:
                raise ScanError("virus scanner reply is too long")
        return buffer.rstrip(b"\0").decode("utf-8", errors="replace").strip()

    def _parse(self, reply: str) -> ScanResult:
        # clamd's clean verdict is exactly "stream: OK"; anything else that merely
        # ends in "OK" is not a verdict we understand, so it fails closed.
        if reply == "stream: OK":
            return ScanResult(clean=True, signature=None, scanner=self.name)
        if reply.startswith("stream: ") and reply.endswith(" FOUND"):
            signature = reply.removeprefix("stream:").removesuffix("FOUND").strip()
            return ScanResult(clean=False, signature=signature, scanner=self.name)
        if "size limit" in reply:
            raise ScanTooLarge(f"virus scanner error: {reply}")
        raise ScanError(f"virus scanner error: {reply or 'empty reply'}")
