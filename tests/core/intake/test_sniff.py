import pytest

from packages.core.intake.sniff import (
    Detected,
    UnsupportedFile,
    detect,
    download_filename,
    sanitize_filename,
)

ANDROID_CHAT = (
    "12/03/2021, 10:15 - Rahul (Builder): Possession will be in December\n"
    "12/03/2021, 10:16 - Me: Please confirm in writing\n"
)
IOS_CHAT = "\u200e[12/03/21, 10:15:22 AM] Rahul Builder: Possession in December\n"
EMAIL = (
    "Received: from mail.example.com\n"
    "From: sales@builder.example\n"
    "Subject: Possession update\n"
    "\n"
    "Dear customer, possession is delayed.\n"
)


@pytest.mark.parametrize(
    ("data", "filename", "expected"),
    [
        (b"%PDF-1.7\n...", "agreement.pdf", Detected("pdf", "application/pdf")),
        (b"\xff\xd8\xff\xe0jpegdata", "site.jpg", Detected("image", "image/jpeg")),
        (b"\x89PNG\r\n\x1a\npngdata", "site.png", Detected("image", "image/png")),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "site.webp", Detected("image", "image/webp")),
        (b"\x00\x00\x00\x18ftypheic\x00\x00", "IMG_0001.HEIC", Detected("image", "image/heic")),
        (ANDROID_CHAT.encode(), "WhatsApp Chat.txt", Detected("whatsapp_export", "text/plain")),
        (IOS_CHAT.encode(), "_chat.txt", Detected("whatsapp_export", "text/plain")),
        (EMAIL.encode(), "update.eml", Detected("email", "message/rfc822")),
        (EMAIL.encode(), "pasted.txt", Detected("email", "message/rfc822")),
        (b"Notes about my flat", "notes.txt", Detected("text", "text/plain")),
    ],
)
def test_detects_supported_types(data: bytes, filename: str, expected: Detected) -> None:
    assert detect(data, filename) == expected


def test_content_wins_over_a_misleading_extension() -> None:
    assert detect(b"%PDF-1.4", "photo.jpg") == Detected("pdf", "application/pdf")


@pytest.mark.parametrize(
    "data",
    [
        b"\xef\xbb\xbf%PDF-1.4\n...",  # UTF-8 BOM before the header
        b"   \n%PDF-1.4\n...",  # whitespace before the header
        b"\xef\xbb\xbf\r\n %PDF-1.4\n...",  # BOM then whitespace
    ],
)
def test_pdf_header_tolerates_a_short_preamble(data: bytes) -> None:
    # Real-world generators sometimes emit a BOM or whitespace before "%PDF-".
    assert detect(data, "agreement.pdf") == Detected("pdf", "application/pdf")


def test_pdf_header_too_far_into_the_file_is_not_detected() -> None:
    data = b"\x00" * 1024 + b"%PDF-1.4\n..."
    with pytest.raises(UnsupportedFile, match="unsupported file type"):
        detect(data, "agreement.pdf")


@pytest.mark.parametrize(
    ("data", "filename"),
    [
        (b"MZ\x90\x00executable", "agreement.pdf"),
        (b"PK\x03\x04zipdata", "documents.zip"),
        (b"\x00\x01\x02binary", "notes.txt"),
        (b"plain words", "notes.docx"),
        (b"\xff\xfe\x00\x00", "broken.txt"),
    ],
)
def test_unsupported_content_is_refused(data: bytes, filename: str) -> None:
    with pytest.raises(UnsupportedFile, match="unsupported file type"):
        detect(data, filename)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("agreement.pdf", "agreement.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\buyer\\Agreement Final.pdf", "Agreement Final.pdf"),
        ("bad\x00name\x1f.pdf", "badname.pdf"),
        ("", "upload"),
        ("   ", "upload"),
        ("..", "upload"),
        ("आवंटन पत्र.pdf", "आवंटन पत्र.pdf"),
    ],
)
def test_filenames_are_sanitised(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_long_filenames_are_truncated_keeping_the_extension() -> None:
    name = sanitize_filename("a" * 400 + ".pdf")
    assert len(name) == 255
    assert name.endswith(".pdf")


@pytest.mark.parametrize("brand", [b"ftyphevc", b"ftypmsf1", b"ftypheif"])
def test_other_iphone_heif_brands_are_images(brand: bytes) -> None:
    assert detect(b"\x00\x00\x00\x18" + brand + b"\x00\x00", "IMG.HEIC") == Detected(
        "image", "image/heic"
    )


def test_zero_width_joiners_in_indic_names_are_kept() -> None:
    name = "\u0915\u094d\u200d\u0937 \u092a\u0924\u094d\u0930.pdf"
    assert sanitize_filename(name) == name


def test_bidi_override_is_still_removed() -> None:
    assert sanitize_filename("invoice\u202efdp.exe") == "invoicefdp.exe"


@pytest.mark.parametrize(
    ("data", "filename"),
    [
        (b"<html><!--%PDF-1.4--><script>alert(1)</script></html>", "evil.html"),
        (b"PK\x03\x04" + b"\x00" * 26 + b"%PDF-1.4", "payload.jar"),
        (b"MZ\x90\x00" + b"\x00" * 60 + b"%PDF-1.4", "invoice.pdf"),
        (b"\x00" * 200 + b"%PDF-1.4\n...", "agreement.pdf"),
    ],
)
def test_polyglots_with_a_buried_pdf_header_are_refused(data: bytes, filename: str) -> None:
    with pytest.raises(UnsupportedFile, match="unsupported file type"):
        detect(data, filename)


@pytest.mark.parametrize(
    ("original", "media_type", "expected"),
    [
        ("payload.exe", "application/pdf", "payload.exe.pdf"),
        ("agreement.pdf", "application/pdf", "agreement.pdf"),
        ("agreement.PDF", "application/pdf", "agreement.PDF"),
        ("site.jpg", "image/jpeg", "site.jpg"),
        ("site.jpeg", "image/jpeg", "site.jpeg"),
        ("site.JPEG", "image/jpeg", "site.JPEG"),
        ("photo", "image/jpeg", "photo.jpg"),
        ("site.png", "image/png", "site.png"),
        ("photo.pdf", "image/png", "photo.pdf.png"),
        ("site.webp", "image/webp", "site.webp"),
        ("IMG_0001.HEIC", "image/heic", "IMG_0001.HEIC"),
        ("IMG_0001", "image/heic", "IMG_0001.heic"),
        ("update.eml", "message/rfc822", "update.eml"),
        ("pasted.txt", "message/rfc822", "pasted.txt.eml"),
        ("notes.txt", "text/plain", "notes.txt"),
        ("notes", "text/plain", "notes.txt"),
    ],
)
def test_download_filename_carries_the_detected_extension(
    original: str, media_type: str, expected: str
) -> None:
    assert download_filename(original, media_type) == expected


def test_download_filename_leaves_unknown_media_types_alone() -> None:
    assert download_filename("weird", "application/octet-stream") == "weird"
