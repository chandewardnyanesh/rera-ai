import os
import uuid

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from packages.core.storage.crypto import (
    MAGIC,
    DecryptionError,
    decrypt,
    decrypt_document,
    document_aad,
    encrypt,
    encrypt_document,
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
    case_a, case_b = uuid.uuid4(), uuid.uuid4()
    doc_a, doc_b = uuid.uuid4(), uuid.uuid4()
    values = {
        document_aad(case_a, doc_a),
        document_aad(case_a, doc_b),
        document_aad(case_b, doc_a),
        document_aad(case_b, doc_b),
    }
    assert len(values) == 4


def test_wrapped_key_with_the_wrong_master_key_is_rejected() -> None:
    case_id = uuid.uuid4()
    wrapped = wrap_data_key(generate_data_key(), kek=KEY, case_id=case_id)
    with pytest.raises(DecryptionError):
        unwrap_data_key(wrapped, kek=os.urandom(32), case_id=case_id)


def test_tampered_wrapped_key_is_rejected() -> None:
    case_id = uuid.uuid4()
    wrapped = bytearray(wrap_data_key(generate_data_key(), kek=KEY, case_id=case_id))
    wrapped[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        unwrap_data_key(bytes(wrapped), kek=KEY, case_id=case_id)


def test_wrap_rejects_a_short_data_key() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        wrap_data_key(b"short", kek=KEY, case_id=uuid.uuid4())


def test_decrypt_rejects_a_short_key() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        decrypt(encrypt(b"x", key=KEY, aad=AAD), key=b"short", aad=AAD)


def test_tampered_nonce_is_rejected() -> None:
    blob = bytearray(encrypt(b"agreement", key=KEY, aad=AAD))
    nonce_start = len(MAGIC)
    blob[nonce_start] ^= 0x01
    with pytest.raises(DecryptionError):
        decrypt(bytes(blob), key=KEY, aad=AAD)


def test_relabelled_header_is_rejected() -> None:
    blob = encrypt(b"agreement", key=KEY, aad=AAD)

    # Simply swapping the header back and forth on an otherwise-untouched
    # blob is a no-op: nothing about the authenticated bytes has changed.
    relabelled = b"RAE2" + blob[len(MAGIC) :]
    restored = MAGIC + relabelled[len(MAGIC) :]
    assert restored == blob
    assert decrypt(restored, key=KEY, aad=AAD) == b"agreement"

    # This is the actual downgrade the header binding prevents: a blob
    # genuinely produced under a "RAE2" AAD (a hypothetical future format
    # that also binds its own header), then relabelled to look like a
    # "RAE1" blob and handed to our decrypt with the same aad the "RAE2"
    # side used. Without header binding, our decrypt's AAD would just be
    # that passed-through aad, which matches the real tag -> the relabelled
    # blob would decrypt successfully. With header binding, our decrypt
    # always additionally mixes in our own hardcoded "RAE1" magic, so it
    # can never be fooled into accepting a differently-labelled blob no
    # matter what aad the caller passes.
    nonce = os.urandom(12)
    downgraded_ciphertext = AESGCM(KEY).encrypt(nonce, b"agreement", b"RAE2" + AAD)
    downgraded_blob = MAGIC + nonce + downgraded_ciphertext
    with pytest.raises(DecryptionError):
        decrypt(downgraded_blob, key=KEY, aad=b"RAE2" + AAD)


def test_wrapped_key_cannot_be_used_as_a_document() -> None:
    case_id = uuid.uuid4()
    wrapped = wrap_data_key(generate_data_key(), kek=KEY, case_id=case_id)
    with pytest.raises(DecryptionError):
        decrypt_document(wrapped, dek=KEY, case_id=case_id, document_id=uuid.uuid4())


def test_document_moved_to_another_case_is_rejected() -> None:
    dek = generate_data_key()
    document_id = uuid.uuid4()
    blob = encrypt_document(b"agreement", dek=dek, case_id=uuid.uuid4(), document_id=document_id)
    with pytest.raises(DecryptionError):
        decrypt_document(blob, dek=dek, case_id=uuid.uuid4(), document_id=document_id)


def test_empty_associated_data_is_rejected() -> None:
    with pytest.raises(ValueError, match="associated data must not be empty"):
        encrypt(b"x", key=KEY, aad=b"")
    with pytest.raises(ValueError, match="associated data must not be empty"):
        decrypt(encrypt(b"x", key=KEY, aad=AAD), key=KEY, aad=b"")


def test_memoryview_input_is_accepted() -> None:
    blob = encrypt(b"agreement", key=KEY, aad=AAD)
    assert decrypt(memoryview(blob), key=KEY, aad=AAD) == b"agreement"


def test_known_answer_vector() -> None:
    # If this fails, the stored-blob format changed: that needs a migration,
    # not a test update.
    HEX = (
        "524145315e3c25571a3bc6d23d4ef792fbb3087d00c5abf1ba43afce074a639c635a1b5"
        "ce296776e22a5675874ef4492aa"
    )
    key = bytes(range(32))
    aad = b"doc:fixed"
    assert decrypt(bytes.fromhex(HEX), key=key, aad=aad) == b"RERA AI format v1"
