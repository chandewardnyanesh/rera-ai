import socket
import struct
from dataclasses import dataclass
from typing import Protocol

from packages.core.settings import Settings


class ScanError(Exception):
    """The scan could not be completed. Treat the file as unsafe."""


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
        self, *, host: str, port: int, timeout: float = 30.0, chunk_size: int = 64 * 1024
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        self._address = (host, port)
        self._timeout = timeout
        self._chunk_size = chunk_size

    @classmethod
    def from_settings(cls, settings: Settings) -> "ClamdScanner":
        return cls(host=settings.clamd_host, port=settings.clamd_port)

    def scan(self, data: bytes) -> ScanResult:
        try:
            with socket.create_connection(self._address, timeout=self._timeout) as sock:
                sock.sendall(b"zINSTREAM\0")
                for start in range(0, len(data), self._chunk_size):
                    chunk = data[start : start + self._chunk_size]
                    sock.sendall(struct.pack("!L", len(chunk)) + chunk)
                sock.sendall(struct.pack("!L", 0))
                reply = self._read_reply(sock)
        except OSError as err:
            raise ScanError(f"virus scanner unreachable: {err}") from err
        return self._parse(reply)

    @staticmethod
    def _read_reply(sock: socket.socket) -> str:
        buffer = b""
        while not buffer.endswith(b"\0"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            buffer += chunk
        return buffer.rstrip(b"\0").decode("utf-8", errors="replace").strip()

    def _parse(self, reply: str) -> ScanResult:
        if reply.endswith(" OK"):
            return ScanResult(clean=True, signature=None, scanner=self.name)
        if reply.endswith(" FOUND"):
            signature = reply.removeprefix("stream:").removesuffix("FOUND").strip()
            return ScanResult(clean=False, signature=signature, scanner=self.name)
        raise ScanError(f"virus scanner error: {reply or 'empty reply'}")
