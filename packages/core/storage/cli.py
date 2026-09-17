"""Storage commands for local development.

python -m packages.core.storage.cli ensure-bucket
"""

import argparse
import sys
from collections.abc import Sequence

from packages.core.settings import settings
from packages.core.storage.blobstore import S3BlobStore


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ensure-bucket", help="create the document bucket if missing")
    parser.parse_args(argv)

    if settings.environment == "production":
        print(
            "ensure-bucket is for local development; create production buckets "
            "in the provider console",
            file=sys.stderr,
        )
        return 1
    S3BlobStore.from_settings(settings).ensure_bucket()
    print(f"bucket ready: {settings.s3_bucket}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
