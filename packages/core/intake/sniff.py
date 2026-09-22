import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_FILENAME = 255
# Some generators emit a UTF-8 BOM or whitespace before "%PDF-". Only that is
# tolerated: allowing arbitrary bytes would let a polyglot (an HTML page, a ZIP,
# or an executable with "%PDF-" tucked near its start) pass as a PDF.
_PDF_SNIFF_WINDOW = 1024
_UTF8_BOM = b"\xef\xbb\xbf"

_WHATSAPP_LINE = re.compile(r"^\[?\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}")
_EMAIL_FROM = re.compile(r"(?im)^from:\s")
_EMAIL_OTHER = re.compile(r"(?im)^(subject|date|received|message-id|to):\s")
_HEIC_BRANDS = {
    b"ftypheic",
    b"ftypheix",
    b"ftypheim",
    b"ftypheis",
    b"ftyphevc",
    b"ftypmif1",
    b"ftypmsf1",
    b"ftypheif",
}
# Zero-width joiner/non-joiner shape Indic scripts correctly and are kept; every
# other control or format character (including bidi overrides such as U+202E,
# used to disguise "exe" as "pdf") is removed.
_KEPT_FORMAT_CHARS = {"\u200c", "\u200d"}


class UnsupportedFile(ValueError):
    pass


@dataclass(frozen=True)
class Detected:
    kind: str
    media_type: str


_UNSUPPORTED = (
    "unsupported file type; upload a PDF, a JPEG/PNG/WEBP/HEIC photo, "
    "a WhatsApp chat export (.txt), or an email (.eml)"
)


def detect(data: bytes, filename: str) -> Detected:
    """Identify a file from its bytes. The filename only separates text kinds."""
    if _is_pdf(data):
        return Detected("pdf", "application/pdf")
    if data.startswith(b"\xff\xd8\xff"):
        return Detected("image", "image/jpeg")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return Detected("image", "image/png")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return Detected("image", "image/webp")
    if data[4:12] in _HEIC_BRANDS:
        return Detected("image", "image/heic")

    text = _as_text(data)
    suffix = PurePosixPath(filename).suffix.lower()
    if text is None or suffix not in {".txt", ".eml"}:
        raise UnsupportedFile(_UNSUPPORTED)
    if suffix == ".eml" or _looks_like_email(text):
        return Detected("email", "message/rfc822")
    if _looks_like_whatsapp(text):
        return Detected("whatsapp_export", "text/plain")
    return Detected("text", "text/plain")


def _is_pdf(data: bytes) -> bool:
    index = data.find(b"%PDF-", 0, _PDF_SNIFF_WINDOW)
    if index < 0:
        return False
    preamble = data[:index].removeprefix(_UTF8_BOM)
    return preamble.strip(b" \t\r\n\f") == b""


def _as_text(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _looks_like_email(text: str) -> bool:
    head = text[:4096]
    return bool(_EMAIL_FROM.search(head) and _EMAIL_OTHER.search(head))


def _looks_like_whatsapp(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.lstrip("﻿‎‏").strip()
        if stripped:
            return bool(_WHATSAPP_LINE.match(stripped))
    return False


_DOWNLOAD_EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "message/rfc822": ".eml",
    "text/plain": ".txt",
}
_JPEG_ALIASES = {".jpeg"}


def download_filename(original_filename: str, media_type: str) -> str:
    """The name to offer on download: always ending in the detected type's extension.

    A file detected as `pdf` but uploaded as `payload.exe` downloads as
    `payload.exe.pdf`, so a user cannot be tricked into running it.
    """
    extension = _DOWNLOAD_EXTENSIONS.get(media_type)
    if extension is None:
        return original_filename
    lowered = original_filename.lower()
    if lowered.endswith(extension):
        return original_filename
    if extension == ".jpg" and any(lowered.endswith(alias) for alias in _JPEG_ALIASES):
        return original_filename
    return original_filename + extension


def sanitize_filename(raw: str) -> str:
    """A display-safe base name: no path, no control characters, <= 255 chars."""
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = "".join(
        ch for ch in name if unicodedata.category(ch)[0] != "C" or ch in _KEPT_FORMAT_CHARS
    ).strip()
    if name in {"", ".", ".."}:
        return "upload"
    if len(name) > MAX_FILENAME:
        suffix = PurePosixPath(name).suffix[:16]
        name = name[: MAX_FILENAME - len(suffix)] + suffix
    return name
