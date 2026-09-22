from packages.core.accounts.otp import Channel
from packages.core.storage.scanner import ScanError, ScanResult

CLEAN = ScanResult(clean=True, signature=None, scanner="stub")
INFECTED = ScanResult(clean=False, signature="Eicar-Test-Signature", scanner="stub")


class StubScanner:
    """A scanner that returns a fixed result, or raises, and counts its calls."""

    def __init__(self, result: ScanResult = CLEAN, error: ScanError | None = None) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    def scan(self, data: bytes) -> ScanResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


class RecordingSender:
    """An OTP sender that records codes instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, str]] = []

    def send(self, channel: Channel, destination: str, code: str) -> None:
        self.sent.append((channel, destination, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][2]
