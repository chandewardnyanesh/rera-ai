from typing import Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from packages.core.settings import Settings


class BlobNotFound(KeyError):
    """No blob is stored under the requested key."""


class BlobStore(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class InMemoryBlobStore:
    """Test double. Not for production use."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self.blobs[key] = bytes(data)

    def get(self, key: str) -> bytes:
        try:
            return self.blobs[key]
        except KeyError as err:
            raise BlobNotFound(key) from err

    def delete(self, key: str) -> None:
        self.blobs.pop(key, None)


# Explicit client behaviour: bounded waits so a hung store cannot pin an upload
# worker, bounded retries, and checksums only where the operation requires them
# (some S3-compatible stores reject botocore's newer default checksum headers).
S3_CLIENT_CONFIG = Config(
    connect_timeout=5,
    read_timeout=60,
    retries={"total_max_attempts": 3, "mode": "standard"},
    request_checksum_calculation="when_required",
    response_checksum_validation="when_required",
)


class S3BlobStore:
    """Any S3-compatible store: Cloudflare R2 in production, SeaweedFS locally."""

    def __init__(self, *, bucket: str, client: Any) -> None:
        self._bucket = bucket
        self._client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> "S3BlobStore":
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
            region_name=settings.s3_region,
            config=S3_CLIENT_CONFIG,
        )
        return cls(bucket=settings.s3_bucket, client=client)

    def put(self, key: str, data: bytes) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data)

    def get(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as err:
            if err.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                raise BlobNotFound(key) from err
            raise
        body: bytes = response["Body"].read()
        return body

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def ensure_bucket(self) -> None:
        """Create the bucket if it does not exist. For local development."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as err:
            if err.response.get("Error", {}).get("Code") not in {"404", "NoSuchBucket"}:
                raise
            self._client.create_bucket(Bucket=self._bucket)
