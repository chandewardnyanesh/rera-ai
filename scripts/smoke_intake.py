"""Check the real local storage and scanner end to end.

docker compose -f infra/docker-compose.yml up -d s3 clamav
.venv/bin/python scripts/smoke_intake.py
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from packages.core.settings import settings  # noqa: E402
from packages.core.storage.blobstore import BlobNotFound, S3BlobStore  # noqa: E402
from packages.core.storage.crypto import (  # noqa: E402
    decrypt,
    document_aad,
    encrypt,
    generate_data_key,
)
from packages.core.storage.scanner import ClamdScanner  # noqa: E402

# The EICAR anti-virus test string, split so this file itself is not flagged.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def main() -> int:
    scanner = ClamdScanner.from_settings(settings)
    clean = scanner.scan(b"%PDF-1.7 smoke test")
    infected = scanner.scan(EICAR)
    scanner_ok = clean.clean and not infected.clean
    print(
        f"clamd: clean file passed={clean.clean}, EICAR caught={not infected.clean} "
        f"({infected.signature})"
    )

    store = S3BlobStore.from_settings(settings)
    store.ensure_bucket()
    dek, case_id, document_id = generate_data_key(), uuid.uuid4(), uuid.uuid4()
    key = f"smoke/{document_id}"
    aad = document_aad(case_id, document_id)
    store.put(key, encrypt(b"smoke", key=dek, aad=aad))
    round_trip = decrypt(store.get(key), key=dek, aad=aad) == b"smoke"
    store.delete(key)
    try:
        store.get(key)
        deleted = False
    except BlobNotFound:
        deleted = True
    print(f"s3: encrypted round trip={round_trip}, delete={deleted}")

    return 0 if scanner_ok and round_trip and deleted else 1


if __name__ == "__main__":
    raise SystemExit(main())
