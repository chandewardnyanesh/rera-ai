"""AES-256-GCM envelope encryption for stored documents.

Blob layout: MAGIC (4 bytes) | nonce (12 bytes) | ciphertext+tag (>= 16 bytes).
"""

import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"RAE1"
NONCE_BYTES = 12
TAG_BYTES = 16
KEY_BYTES = 32


class DecryptionError(Exception):
    """A blob could not be authenticated. Never return partial plaintext."""


def _check_key(key: bytes) -> None:
    if len(key) != KEY_BYTES:
        raise ValueError(f"keys must be exactly {KEY_BYTES} bytes")


def generate_data_key() -> bytes:
    return AESGCM.generate_key(bit_length=KEY_BYTES * 8)


def encrypt(plaintext: bytes, *, key: bytes, aad: bytes) -> bytes:
    _check_key(key)
    nonce = os.urandom(NONCE_BYTES)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def decrypt(blob: bytes, *, key: bytes, aad: bytes) -> bytes:
    _check_key(key)
    if not blob.startswith(MAGIC):
        raise DecryptionError("not an encrypted RERA AI blob")
    header = len(MAGIC) + NONCE_BYTES
    if len(blob) < header + TAG_BYTES:
        raise DecryptionError("encrypted blob is truncated")
    nonce = blob[len(MAGIC) : header]
    try:
        return AESGCM(key).decrypt(nonce, blob[header:], aad)
    except InvalidTag as err:
        raise DecryptionError("encrypted blob failed authentication") from err


def _dek_aad(case_id: uuid.UUID) -> bytes:
    return b"dek:" + case_id.bytes


def document_aad(document_id: uuid.UUID) -> bytes:
    return b"doc:" + document_id.bytes


def wrap_data_key(dek: bytes, *, kek: bytes, case_id: uuid.UUID) -> bytes:
    _check_key(dek)
    return encrypt(dek, key=kek, aad=_dek_aad(case_id))


def unwrap_data_key(wrapped: bytes, *, kek: bytes, case_id: uuid.UUID) -> bytes:
    dek = decrypt(wrapped, key=kek, aad=_dek_aad(case_id))
    _check_key(dek)
    return dek
