from collections.abc import Iterator

import boto3
import pytest
from moto import mock_aws

from packages.core.storage.blobstore import (
    BlobNotFound,
    BlobStore,
    InMemoryBlobStore,
    S3BlobStore,
)

BUCKET = "test-bucket"


def _client():  # type: ignore[no-untyped-def]
    return boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )


@pytest.fixture(params=["memory", "s3"])
def store(request: pytest.FixtureRequest) -> Iterator[BlobStore]:
    if request.param == "memory":
        yield InMemoryBlobStore()
        return
    with mock_aws():
        client = _client()
        client.create_bucket(Bucket=BUCKET)
        yield S3BlobStore(bucket=BUCKET, client=client)


def test_put_then_get_round_trips(store: BlobStore) -> None:
    store.put("cases/a/documents/b", b"\x00\x01ciphertext")
    assert store.get("cases/a/documents/b") == b"\x00\x01ciphertext"


def test_missing_key_raises_blob_not_found(store: BlobStore) -> None:
    with pytest.raises(BlobNotFound):
        store.get("cases/a/documents/missing")


def test_delete_removes_the_blob(store: BlobStore) -> None:
    store.put("k", b"v")
    store.delete("k")
    with pytest.raises(BlobNotFound):
        store.get("k")


def test_deleting_a_missing_key_is_harmless(store: BlobStore) -> None:
    store.delete("never-existed")


def test_ensure_bucket_creates_it_once() -> None:
    with mock_aws():
        store = S3BlobStore(bucket="fresh-bucket", client=_client())
        store.ensure_bucket()
        store.ensure_bucket()
        store.put("k", b"v")
        assert store.get("k") == b"v"
