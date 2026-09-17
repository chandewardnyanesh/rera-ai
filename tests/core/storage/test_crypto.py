import os
import uuid

import pytest

from packages.core.storage.crypto import (
    MAGIC,
    DecryptionError,
    decrypt,
    document_aad,
    encrypt,
    generate_data_key,
    unwrap_data_key,
    wrap_data_key,
)

KEY = os.urandom(32)
AAD = b"doc:test"


def test_round_trip() -> None:
    assert decrypt(encrypt(b"agreement", key=KEY, aad=AAD), key=KEY, aad=AAD) == b"agreement"


def test_blob_carries_the_format_header() -> None:
    assert encrypt(b"x", key=KEY, aad=AAD).startswith(MAGIC)


def test_encrypting_twice_gives_different_blobs() -> None:
    assert encrypt(b"same", key=KEY, aad=AAD) != encrypt(b"same", key=KEY, aad=AAD)


def test_empty_plaintext_round_trips() -> None:
    assert decrypt(encrypt(b"", key=KEY, aad=AAD), key=KEY, aad=AAD) == b""


def test_tampered_blob_is_rejected() -> None:
    blob = bytearray(encrypt(b"agreement", key=KEY, aad=AAD))
    blob[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        decrypt(bytes(blob), key=KEY, aad=AAD)


def test_wrong_associated_data_is_rejected() -> None:
    blob = encrypt(b"agreement", key=KEY, aad=AAD)
    with pytest.raises(DecryptionError):
        decrypt(blob, key=KEY, aad=b"doc:other")


def test_wrong_key_is_rejected() -> None:
    blob = encrypt(b"agreement", key=KEY, aad=AAD)
    with pytest.raises(DecryptionError):
        decrypt(blob, key=os.urandom(32), aad=AAD)


def test_blob_without_header_is_rejected() -> None:
    with pytest.raises(DecryptionError, match="not an encrypted"):
        decrypt(b"plain text that was never encrypted", key=KEY, aad=AAD)


def test_truncated_blob_is_rejected() -> None:
    with pytest.raises(DecryptionError):
        decrypt(MAGIC + b"short", key=KEY, aad=AAD)


@pytest.mark.parametrize("length", [0, 16, 31, 33])
def test_keys_must_be_32_bytes(length: int) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        encrypt(b"x", key=b"k" * length, aad=AAD)


def test_data_keys_are_random_and_32_bytes() -> None:
    a, b = generate_data_key(), generate_data_key()
    assert len(a) == 32 and a != b


def test_wrapped_key_round_trips() -> None:
    dek, case_id = generate_data_key(), uuid.uuid4()
    wrapped = wrap_data_key(dek, kek=KEY, case_id=case_id)
    assert dek not in wrapped
    assert unwrap_data_key(wrapped, kek=KEY, case_id=case_id) == dek


def test_wrapped_key_is_bound_to_its_case() -> None:
    wrapped = wrap_data_key(generate_data_key(), kek=KEY, case_id=uuid.uuid4())
    with pytest.raises(DecryptionError):
        unwrap_data_key(wrapped, kek=KEY, case_id=uuid.uuid4())


def test_document_aad_is_unique_per_document() -> None:
    assert document_aad(uuid.uuid4()) != document_aad(uuid.uuid4())
