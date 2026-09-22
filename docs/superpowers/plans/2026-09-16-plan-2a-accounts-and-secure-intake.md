# RERA AI — Plan 2A: Accounts & Secure Document Intake Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a homebuyer sign in with a one-time code, open a case, and upload
evidence that is virus-scanned, deduplicated, and stored encrypted — and close
out the items Plan 1 handed forward.

**Architecture:** Everything that reasons stays in `packages/core` behind small
interfaces (`OtpSender`, `BlobStore`, `Scanner`), so tests use in-process fakes and
production swaps in MSG91, Cloudflare R2, and ClamAV. Each case gets its own data
key, wrapped by a master key; every stored blob is AES-256-GCM encrypted with its
document id as associated data, so blobs cannot be swapped between documents
undetected. The API layer validates, authenticates, delegates, and serialises —
nothing more.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2,
`cryptography` (AES-GCM), boto3 (S3 API), `moto` (S3 test double), ClamAV
(`clamd` INSTREAM protocol), SeaweedFS (local S3), pytest.

**Plan 2B** (document processing: text extraction, OCR, chunking, WhatsApp/email
/photo parsers, worker pipeline) builds on this plan's `documents` table.

---

## Decisions made while writing this plan

Each was checked against reality, not assumed.

| Decision | Why |
|---|---|
| **pypdfium2, not PyMuPDF** (Plan 2B) | PyMuPDF is dual-licensed AGPL-3.0 / Artifex commercial. A SaaS backend using it owes source disclosure or a paid licence. pypdfium2 is BSD-3/Apache-2.0. |
| **Tesseract first, PaddleOCR optional** (Plan 2B) | Both are licence-safe and both install here. Tesseract is far lighter on an 8 GB VPS. OCR sits behind an interface; PaddleOCR is adopted only if it measurably reads real scans better. |
| **SeaweedFS for local S3, not MinIO** | `minio/minio` no longer resolves on Docker Hub. SeaweedFS (Apache-2.0) was verified here with boto3: put, get, and `NoSuchKey` all behave. |
| **`clamav/clamav:stable-debian`, not `:stable`** | `:stable` has no ARM64 build. The Debian variant runs on Apple Silicon, detects EICAR (`stream: Eicar-Test-Signature FOUND`), and returns `stream: OK` for clean data. |
| **ClamAV costs ~1 GB RAM** | Measured at ~1.0 GiB resident. Budget for it on the Hetzner CX32. |
| **Dev OTP sender logs codes; production refuses to start with it** | DLT registration for SMS is still pending. The app must not silently run in production without a real sender. |
| **No invented MCLR data** | The importer reads a founder-curated CSV of SBI's published rates. Test data is explicitly synthetic and dated in the 1990s so it can never be mistaken for real history. |

---

## Day Map

| Day | Tasks | Deliverable |
|---|---|---|
| 1 | 1–2 | New dependencies, hardened settings, rolled-back DB test fixture |
| 2 | 3–4 | Corpus load CLI; MCLR CSV importer |
| 3 | 5–6 | Triage reads rates from the DB; safe error messages |
| 4 | 7–8 | Accounts schema; phone/email normalisation |
| 5 | 9–10 | OTP challenges; sessions and auth API |
| 6 | 11–12 | Envelope encryption; cases and documents schema |
| 7 | 13–14 | Blob storage; virus scanning |
| 8 | 15–16 | File-type detection; case and upload services |
| 9 | 17 | Cases and documents API |
| 10 | 18 | Local stack (SeaweedFS + ClamAV) and end-to-end smoke check |

---

## File Structure

| Path | Responsibility |
|---|---|
| `packages/core/settings.py` | All configuration, with a production guard |
| `packages/core/clock.py` | `utcnow()` — one place to get "now" |
| `packages/core/corpus/cli.py` | Load `corpus-data/` into the database |
| `packages/core/relief/rates_store.py` | Read/import MCLR history |
| `packages/core/relief/cli.py` | `import-mclr` command |
| `reference-data/mclr/README.md` | Where real SBI MCLR data comes from and its CSV format |
| `packages/core/accounts/models.py` | `User`, `OtpChallenge`, `AuthSession` |
| `packages/core/accounts/identifiers.py` | Indian mobile and email normalisation |
| `packages/core/accounts/otp.py` | Issue and verify one-time codes |
| `packages/core/accounts/users.py` | Find or create the user behind a verified identity |
| `packages/core/accounts/sessions.py` | Opaque bearer tokens, stored hashed |
| `packages/core/storage/crypto.py` | AES-256-GCM envelope encryption |
| `packages/core/storage/blobstore.py` | `BlobStore` protocol, S3 and in-memory stores |
| `packages/core/storage/scanner.py` | `Scanner` protocol, `clamd` client |
| `packages/core/storage/cli.py` | `ensure-bucket` for local development |
| `packages/core/intake/models.py` | `Case`, `Document`, `DocumentAccess` |
| `packages/core/intake/sniff.py` | Content-based file-type detection, filename sanitising |
| `packages/core/intake/cases.py` | Create and look up cases |
| `packages/core/intake/upload.py` | Accept, scan, encrypt, store, and read documents |
| `apps/api/deps.py` | Session, auth, and infrastructure dependencies |
| `apps/api/routes/auth.py` | `/v1/auth/*` |
| `apps/api/routes/cases.py` | `/v1/cases/*` |
| `scripts/smoke_intake.py` | Check real SeaweedFS + ClamAV end to end |
| `tests/conftest.py` | `db_session` — every test's writes are rolled back |
| `tests/api/conftest.py` | Dependency overrides for API tests |

---

### Task 1: Dependencies and hardened settings

**Files:**
- Modify: `pyproject.toml`
- Modify: `packages/core/settings.py`
- Create: `packages/core/clock.py`
- Modify: `.env.example`
- Test: `tests/core/test_settings.py`

- [ ] **Step 1: Add dependencies**

In `pyproject.toml`, add to `[project] dependencies`:

```toml
    "cryptography>=44",
    "boto3>=1.35",
    "python-multipart>=0.0.20",
```

and add `"moto[s3]>=5.0"` to the `dev` extra. Then:

Run: `.venv/bin/pip install -e ".[dev]"`
Expected: installs without error

- [ ] **Step 2: Write the failing settings tests**

Append to `tests/core/test_settings.py` (move the two new imports to the top of the
file with the existing ones, or ruff reports E402):

```python
import base64

from packages.core.settings import DEV_MASTER_KEY_B64, DEV_OTP_SECRET


def test_master_key_decodes_to_32_bytes() -> None:
    assert len(Settings().master_key()) == 32


def test_master_key_of_wrong_length_is_rejected() -> None:
    short = base64.b64encode(b"x" * 16).decode()
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings(master_key_b64=short)


def test_master_key_that_is_not_base64_is_rejected() -> None:
    with pytest.raises(ValidationError, match="base64"):
        Settings(master_key_b64="not base64 !!")


def test_production_refuses_development_secrets() -> None:
    with pytest.raises(ValidationError, match="development OTP secret"):
        Settings(environment="production")


def test_production_refuses_the_console_otp_sender() -> None:
    real_key = base64.b64encode(b"k" * 32).decode()
    with pytest.raises(ValidationError, match="console OTP sender"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value",
            master_key_b64=real_key,
        )


def test_development_defaults_are_the_published_dev_values() -> None:
    s = Settings()
    assert s.otp_secret.get_secret_value() == DEV_OTP_SECRET
    assert s.master_key_b64.get_secret_value() == DEV_MASTER_KEY_B64


def test_secrets_do_not_appear_in_repr() -> None:
    assert DEV_OTP_SECRET not in repr(Settings())
```

- [ ] **Step 3: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/core/test_settings.py -v`
Expected: FAIL — `ImportError: cannot import name 'DEV_MASTER_KEY_B64'`

- [ ] **Step 4: Rewrite `packages/core/settings.py`**

```python
import base64
import binascii
from decimal import Decimal
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.core.relief.rate_periods import validate_spread

# Published development values. The production guard refuses to start with them.
DEV_OTP_SECRET = "dev-only-otp-secret-do-not-use-in-production"
DEV_MASTER_KEY_B64 = base64.b64encode(b"\x00" * 32).decode()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rera:rera@localhost:5432/rera"
    redis_url: str = "redis://localhost:6379/0"
    environment: Literal["development", "test", "production"] = "development"

    # Prescribed interest = SBI highest MCLR + this spread, as a fraction (0.02 = 2%).
    # Config, NOT a constant — verify against current Maharashtra rules.
    # Parsed from its string form, so no float ever touches it, and validated here
    # so a bad value stops the process at startup instead of failing every request.
    interest_spread_over_mclr: Decimal = Decimal("0.02")

    # Accounts. Only the console sender exists until DLT registration completes;
    # production refuses to start with it.
    otp_secret: SecretStr = SecretStr(DEV_OTP_SECRET)
    otp_sender: Literal["console"] = "console"
    session_ttl_days: int = Field(default=30, ge=1, le=90)

    # Document storage. The master key (KEK) wraps a data key per case.
    master_key_b64: SecretStr = SecretStr(DEV_MASTER_KEY_B64)
    master_key_id: str = "v1"
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_bucket: str = "rera-documents"
    s3_access_key_id: SecretStr = SecretStr("rera-dev")
    s3_secret_access_key: SecretStr = SecretStr("rera-dev-secret")
    s3_region: str = "us-east-1"

    # Virus scanning and upload limits.
    clamd_host: str = "localhost"
    clamd_port: int = 3310
    max_upload_bytes: int = Field(default=25 * 1024 * 1024, gt=0)

    @field_validator("interest_spread_over_mclr")
    @classmethod
    def _spread_is_plausible(cls, value: Decimal) -> Decimal:
        validate_spread(value)
        return value

    @field_validator("master_key_b64")
    @classmethod
    def _master_key_is_32_bytes(cls, value: SecretStr) -> SecretStr:
        try:
            raw = base64.b64decode(value.get_secret_value(), validate=True)
        except (binascii.Error, ValueError) as err:
            raise ValueError("master_key_b64 must be base64") from err
        if len(raw) != 32:
            raise ValueError("master_key_b64 must decode to exactly 32 bytes")
        return value

    @model_validator(mode="after")
    def _production_guard(self) -> "Settings":
        if self.environment != "production":
            return self
        if self.otp_secret.get_secret_value() == DEV_OTP_SECRET:
            raise ValueError("production must not use the development OTP secret")
        if self.master_key_b64.get_secret_value() == DEV_MASTER_KEY_B64:
            raise ValueError("production must not use the development master key")
        if self.otp_sender == "console":
            raise ValueError("production must not use the console OTP sender")
        return self

    def master_key(self) -> bytes:
        return base64.b64decode(self.master_key_b64.get_secret_value())


settings = Settings()
```

- [ ] **Step 5: Create `packages/core/clock.py`**

```python
from datetime import UTC, datetime


def utcnow() -> datetime:
    """The single source of "now" for timestamps the application writes."""
    return datetime.now(UTC)
```

- [ ] **Step 6: Extend `.env.example`**

Append:

```
# Accounts. OTP_SECRET must be a long random value in production.
OTP_SECRET=dev-only-otp-secret-do-not-use-in-production
OTP_SENDER=console
SESSION_TTL_DAYS=30

# Document storage. MASTER_KEY_B64 is 32 random bytes, base64-encoded:
#   python -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())"
# Losing it makes every stored document unreadable. Keep it out of the repo.
MASTER_KEY_B64=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
MASTER_KEY_ID=v1
S3_ENDPOINT_URL=http://localhost:8333
S3_BUCKET=rera-documents
S3_ACCESS_KEY_ID=rera-dev
S3_SECRET_ACCESS_KEY=rera-dev-secret
S3_REGION=us-east-1

# Virus scanning and uploads.
CLAMD_HOST=localhost
CLAMD_PORT=3310
MAX_UPLOAD_BYTES=26214400
```

- [ ] **Step 7: Run the tests**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass

- [ ] **Step 8: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add pyproject.toml packages/core/settings.py packages/core/clock.py .env.example tests/core/test_settings.py
git commit -m "feat: add storage, account, and scanning settings with a production guard"
```

---

### Task 2: A database fixture that never leaves rows behind

Every DB test so far cleaned up by hand. From here on, tests use a session bound
to an outer transaction that is always rolled back — even code that calls
`session.commit()` (API routes do) only releases a savepoint.

**Files:**
- Create: `tests/conftest.py`
- Test: `tests/core/test_db_fixture.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/test_db_fixture.py`:

```python
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.db import engine
from packages.core.relief.models import MclrRate

PROBE_DATE = date(1990, 1, 1)


def _count_from_another_connection() -> int:
    with engine.connect() as connection:
        return connection.scalar(
            select(func.count())
            .select_from(MclrRate)
            .where(MclrRate.effective_from == PROBE_DATE)
        ) or 0


def test_committed_work_is_visible_inside_the_fixture(db_session: Session) -> None:
    db_session.add(MclrRate(effective_from=PROBE_DATE, annual_rate=Decimal("0.0900"), source="probe"))
    db_session.commit()
    assert db_session.get(MclrRate, PROBE_DATE) is not None


def test_committed_work_is_invisible_outside_the_fixture(db_session: Session) -> None:
    db_session.add(MclrRate(effective_from=PROBE_DATE, annual_rate=Decimal("0.0900"), source="probe"))
    db_session.commit()
    assert _count_from_another_connection() == 0
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/test_db_fixture.py -v`
Expected: FAIL — `fixture 'db_session' not found`

- [ ] **Step 3: Create `tests/conftest.py`**

```python
from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from packages.core.db import engine


@pytest.fixture
def db_session() -> Iterator[Session]:
    """A session whose work is always rolled back.

    The session joins an outer transaction; `session.commit()` inside code under
    test only releases a savepoint, so nothing is ever written for real.
    """
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/test_db_fixture.py -v`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check .
git add tests/conftest.py tests/core/test_db_fixture.py
git commit -m "test: add a db_session fixture that always rolls back"
```

---

### Task 3: Load the corpus into the database

**Files:**
- Create: `packages/core/corpus/cli.py`
- Test: `tests/core/corpus/test_cli.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/corpus/test_cli.py`:

```python
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.corpus.cli import load, main
from packages.core.corpus.models import CorpusNode
from packages.core.db import engine

CORPUS_DIR = Path(__file__).resolve().parents[3] / "corpus-data"


def _stored_count() -> int:
    with engine.connect() as connection:
        return connection.scalar(select(func.count()).select_from(CorpusNode)) or 0


def test_load_stores_every_provision_version(db_session: Session) -> None:
    assert load(CORPUS_DIR, db_session) == 3
    assert db_session.scalar(select(func.count()).select_from(CorpusNode)) == 3


def test_dry_run_validates_and_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    before = _stored_count()
    assert main([str(CORPUS_DIR), "--dry-run"]) == 0
    assert _stored_count() == before
    assert "dry run" in capsys.readouterr().out


def test_invalid_corpus_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path), "--dry-run"]) == 1
    assert "no corpus files" in capsys.readouterr().err
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.corpus.cli'`

- [ ] **Step 3: Write `packages/core/corpus/cli.py`**

```python
"""Load the curated legal corpus into the database.

    python -m packages.core.corpus.cli corpus-data            # validate and load
    python -m packages.core.corpus.cli corpus-data --dry-run  # validate only
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.orm import Session

from packages.core.corpus.loader import load_corpus_dir
from packages.core.corpus.store import replace_corpus
from packages.core.corpus.validation import CorpusValidationError
from packages.core.db import SessionFactory


def load(directory: Path, session: Session) -> int:
    """Validate `directory` and replace the stored corpus in `session`'s transaction."""
    return replace_corpus(session, load_corpus_dir(directory))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="validate, then roll back")
    args = parser.parse_args(argv)

    session = SessionFactory()
    try:
        count = load(args.directory, session)
        if args.dry_run:
            session.rollback()
            print(f"valid: {count} provision versions (dry run, nothing written)")
        else:
            session.commit()
            print(f"loaded {count} provision versions")
        return 0
    except CorpusValidationError as err:
        session.rollback()
        print(f"corpus invalid: {err}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_cli.py -v`
Expected: 3 passed

- [ ] **Step 5: Load the real corpus once**

Run: `.venv/bin/python -m packages.core.corpus.cli corpus-data`
Expected: `loaded 3 provision versions`

- [ ] **Step 6: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/corpus/cli.py tests/core/corpus/test_cli.py
git commit -m "feat: add a command to load the corpus into the database"
```

---

### Task 4: Import MCLR history from a curated CSV

Real rates come from SBI's published MCLR history, entered by the founder into a
CSV and reviewed. This task never invents rates: its test data is dated 1997 and
labelled synthetic.

**Files:**
- Create: `packages/core/relief/rates_store.py`
- Create: `packages/core/relief/cli.py`
- Create: `reference-data/mclr/README.md`
- Create: `tests/fixtures/mclr/synthetic_rates.csv`
- Test: `tests/core/relief/test_rates_store.py`

- [ ] **Step 1: Create the data README**

Create `reference-data/mclr/README.md`:

```markdown
# SBI MCLR history

`sbi_highest_mclr.csv` in this directory is the source for the `mclr_rates`
table. Delay interest under RERA s.18 is computed from it, so every row must be
traceable to an SBI publication.

## Format

    effective_from,annual_rate,source
    2020-01-10,0.0815,"SBI press release dated ..., <URL>"

- `effective_from`: ISO date the rate took effect (confirm with counsel whether
  the announcement date or the effective date is what the Authority uses).
- `annual_rate`: the highest MCLR as a **fraction** (8.15% is `0.0815`).
  Values outside 0.01–0.30 are rejected.
- `source`: where the figure came from. Required.

## Loading

    python -m packages.core.relief.cli import-mclr reference-data/mclr/sbi_highest_mclr.csv --dry-run
    python -m packages.core.relief.cli import-mclr reference-data/mclr/sbi_highest_mclr.csv

Re-importing the same file changes nothing. A row whose rate differs from what
is stored is refused unless `--allow-correction` is given.
```

- [ ] **Step 2: Create the synthetic fixture**

Create `tests/fixtures/mclr/synthetic_rates.csv`:

```
effective_from,annual_rate,source
1997-01-01,0.0900,SYNTHETIC TEST DATA - not a real SBI rate
1997-04-01,0.0950,SYNTHETIC TEST DATA - not a real SBI rate
1997-07-01,0.1000,SYNTHETIC TEST DATA - not a real SBI rate
```

- [ ] **Step 3: Write the failing test**

Create `tests/core/relief/test_rates_store.py`:

```python
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.db import engine
from packages.core.relief.cli import main
from packages.core.relief.models import MclrRate
from packages.core.relief.rate_periods import RateChange
from packages.core.relief.rates_store import (
    RateImportError,
    import_rates,
    load_rate_changes,
    read_rates_csv,
)

SYNTHETIC = Path(__file__).resolve().parents[2] / "fixtures" / "mclr" / "synthetic_rates.csv"
HEADER = "effective_from,annual_rate,source\n"


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "rates.csv"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def test_reads_the_synthetic_file() -> None:
    rows = read_rates_csv(SYNTHETIC)
    assert [(d, r) for d, r, _ in rows] == [
        (date(1997, 1, 1), Decimal("0.0900")),
        (date(1997, 4, 1), Decimal("0.0950")),
        (date(1997, 7, 1), Decimal("0.1000")),
    ]


def test_wrong_header_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "rates.csv"
    path.write_text("date,rate\n1997-01-01,0.09\n", encoding="utf-8")
    with pytest.raises(RateImportError, match="header must be exactly"):
        read_rates_csv(path)


def test_unparseable_line_is_reported_by_line_number(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,nine percent,src\n")
    with pytest.raises(RateImportError, match="line 2"):
        read_rates_csv(path)


def test_non_finite_rate_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,NaN,src\n")
    with pytest.raises(RateImportError, match="line 2"):
        read_rates_csv(path)


def test_percentage_instead_of_fraction_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,8.85,src\n")
    with pytest.raises(RateImportError, match="outside plausible range"):
        read_rates_csv(path)


def test_duplicate_date_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,0.0900,a\n1997-01-01,0.0950,b\n")
    with pytest.raises(RateImportError, match="duplicate"):
        read_rates_csv(path)


def test_blank_source_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,0.0900,  \n")
    with pytest.raises(RateImportError, match="source must not be blank"):
        read_rates_csv(path)


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(RateImportError, match="no rates"):
        read_rates_csv(_write(tmp_path, ""))


def test_import_inserts_new_rates(db_session: Session) -> None:
    summary = import_rates(db_session, read_rates_csv(SYNTHETIC))
    assert (summary.inserted, summary.unchanged, summary.corrected) == (3, 0, 0)
    assert RateChange(date(1997, 4, 1), Decimal("0.0950")) in load_rate_changes(db_session)


def test_reimporting_the_same_file_changes_nothing(db_session: Session) -> None:
    rows = read_rates_csv(SYNTHETIC)
    import_rates(db_session, rows)
    summary = import_rates(db_session, rows)
    assert (summary.inserted, summary.unchanged, summary.corrected) == (0, 3, 0)


def test_conflicting_rate_is_refused_without_correction_flag(
    db_session: Session, tmp_path: Path
) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    changed = read_rates_csv(_write(tmp_path, "1997-04-01,0.0975,revised\n"))
    with pytest.raises(RateImportError, match="allow-correction"):
        import_rates(db_session, changed)
    stored = db_session.get(MclrRate, date(1997, 4, 1))
    assert stored is not None
    assert stored.annual_rate == Decimal("0.0950")


def test_correction_is_applied_when_allowed(db_session: Session, tmp_path: Path) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    changed = read_rates_csv(_write(tmp_path, "1997-04-01,0.0975,revised\n"))
    summary = import_rates(db_session, changed, allow_correction=True)
    assert summary.corrected == 1
    stored = db_session.get(MclrRate, date(1997, 4, 1))
    assert stored is not None
    assert (stored.annual_rate, stored.source) == (Decimal("0.0975"), "revised")


def test_load_rate_changes_is_chronological(db_session: Session) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    dates = [r.effective_from for r in load_rate_changes(db_session)]
    assert dates == sorted(dates)


def test_cli_dry_run_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    def count() -> int:
        with engine.connect() as connection:
            return connection.scalar(select(func.count()).select_from(MclrRate)) or 0

    before = count()
    assert main(["import-mclr", str(SYNTHETIC), "--dry-run"]) == 0
    assert count() == before
    assert "dry run" in capsys.readouterr().out


def test_cli_reports_a_bad_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["import-mclr", str(_write(tmp_path, "")), "--dry-run"]) == 1
    assert "no rates" in capsys.readouterr().err
```

- [ ] **Step 4: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/relief/test_rates_store.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.relief.rates_store'`

- [ ] **Step 5: Write `packages/core/relief/rates_store.py`**

```python
import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.clock import utcnow
from packages.core.relief.models import MclrRate
from packages.core.relief.rate_periods import RateChange, validate_rate_changes

CSV_COLUMNS = ("effective_from", "annual_rate", "source")

RateRow = tuple[date, Decimal, str]


class RateImportError(ValueError):
    """The MCLR CSV is malformed or conflicts with stored history."""


@dataclass(frozen=True)
class ImportSummary:
    inserted: int
    unchanged: int
    corrected: int


def load_rate_changes(session: Session) -> list[RateChange]:
    """Stored MCLR history, oldest first, in the form the interest engine takes."""
    rows = session.scalars(select(MclrRate).order_by(MclrRate.effective_from)).all()
    return [RateChange(effective_from=r.effective_from, mclr=r.annual_rate) for r in rows]


def read_rates_csv(path: Path) -> list[RateRow]:
    """Parse and validate a curated MCLR CSV. Reports every bad line at once."""
    rows: list[RateRow] = []
    problems: list[str] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != CSV_COLUMNS:
            raise RateImportError(f"{path}: header must be exactly {','.join(CSV_COLUMNS)}")
        for line_no, raw in enumerate(reader, start=2):
            try:
                effective_from = date.fromisoformat((raw["effective_from"] or "").strip())
                rate = Decimal((raw["annual_rate"] or "").strip())
            except (ValueError, InvalidOperation):
                problems.append(f"line {line_no}: unparseable date or rate")
                continue
            if not rate.is_finite():
                problems.append(f"line {line_no}: rate must be a finite number")
                continue
            source = (raw["source"] or "").strip()
            if not source:
                problems.append(f"line {line_no}: source must not be blank")
                continue
            rows.append((effective_from, rate, source))

    if problems:
        raise RateImportError(f"{path}: " + "; ".join(problems))
    if not rows:
        raise RateImportError(f"{path}: no rates")
    try:
        validate_rate_changes([RateChange(effective_from=d, mclr=r) for d, r, _ in rows])
    except (TypeError, ValueError) as err:
        raise RateImportError(f"{path}: {err}") from err
    return rows


def import_rates(
    session: Session, rows: list[RateRow], *, allow_correction: bool = False
) -> ImportSummary:
    """Insert new rates; refuse to change stored ones unless `allow_correction`.

    Nothing is written if any conflict is refused. Flushes; the caller commits.
    """
    existing = {r.effective_from: r for r in session.scalars(select(MclrRate)).all()}
    conflicts = [
        f"{d}: stored {existing[d].annual_rate}, file says {rate}"
        for d, rate, _ in rows
        if d in existing and existing[d].annual_rate != rate
    ]
    if conflicts and not allow_correction:
        raise RateImportError(
            "refusing to overwrite stored rates without --allow-correction: "
            + "; ".join(conflicts)
        )

    inserted = unchanged = corrected = 0
    for d, rate, source in rows:
        row = existing.get(d)
        if row is None:
            session.add(MclrRate(effective_from=d, annual_rate=rate, source=source))
            inserted += 1
        elif row.annual_rate == rate:
            unchanged += 1
        else:
            row.annual_rate = rate
            row.source = source
            row.recorded_at = utcnow()
            corrected += 1
    session.flush()
    return ImportSummary(inserted=inserted, unchanged=unchanged, corrected=corrected)
```

- [ ] **Step 6: Write `packages/core/relief/cli.py`**

```python
"""Relief data commands.

    python -m packages.core.relief.cli import-mclr PATH [--dry-run] [--allow-correction]
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from packages.core.db import SessionFactory
from packages.core.relief.rates_store import RateImportError, import_rates, read_rates_csv


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    mclr = commands.add_parser("import-mclr", help="import SBI MCLR history from CSV")
    mclr.add_argument("path", type=Path)
    mclr.add_argument("--dry-run", action="store_true", help="validate, then roll back")
    mclr.add_argument(
        "--allow-correction",
        action="store_true",
        help="overwrite stored rates that differ from the file",
    )
    args = parser.parse_args(argv)

    session = SessionFactory()
    try:
        summary = import_rates(
            session, read_rates_csv(args.path), allow_correction=args.allow_correction
        )
        counts = (
            f"{summary.inserted} inserted, {summary.unchanged} unchanged, "
            f"{summary.corrected} corrected"
        )
        if args.dry_run:
            session.rollback()
            print(f"valid: {counts} (dry run, nothing written)")
        else:
            session.commit()
            print(counts)
        return 0
    except RateImportError as err:
        session.rollback()
        print(f"import refused: {err}", file=sys.stderr)
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/relief/test_rates_store.py -v`
Expected: 15 passed

- [ ] **Step 8: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/relief/rates_store.py packages/core/relief/cli.py reference-data tests/fixtures/mclr tests/core/relief/test_rates_store.py
git commit -m "feat: import MCLR history from a curated, validated CSV"
```

---

### Task 5: Triage reads MCLR history from the database

Removes the single seeded 2020 rate. With no history loaded, triage says so
(503) instead of computing from nothing.

**Files:**
- Create: `apps/api/__init__.py` (exists), `apps/api/deps.py`
- Modify: `apps/api/main.py`
- Create: `tests/api/conftest.py`
- Modify: `tests/api/test_triage_endpoint.py`

- [ ] **Step 1: Create `apps/api/deps.py`**

```python
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from packages.core.db import SessionFactory
from packages.core.relief.rate_periods import RateChange
from packages.core.relief.rates_store import load_rate_changes


def get_session() -> Iterator[Session]:
    """One session per request. Routes that write must call `session.commit()`."""
    session = SessionFactory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_rate_changes(session: SessionDep) -> list[RateChange]:
    return load_rate_changes(session)
```

- [ ] **Step 2: Create `tests/api/conftest.py`**

```python
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from apps.api.deps import get_rate_changes
from apps.api.main import app
from packages.core.relief.rate_periods import RateChange

FLAT_RATES = (RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),)


@pytest.fixture(autouse=True)
def seeded_rates() -> Iterator[list[RateChange]]:
    """API tests see a known rate history. Mutate the list to vary it."""
    rates = list(FLAT_RATES)
    app.dependency_overrides[get_rate_changes] = lambda: rates
    yield rates
    app.dependency_overrides.pop(get_rate_changes, None)
```

- [ ] **Step 3: Add the failing tests**

Append to `tests/api/test_triage_endpoint.py` (and add the imports shown to the
top of the file):

```python
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from apps.api.deps import get_rate_changes
from packages.core.relief.models import MclrRate
from packages.core.relief.rate_periods import RateChange


def test_missing_rate_history_returns_503(seeded_rates: list[RateChange]) -> None:
    seeded_rates.clear()
    response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 503
    assert "rate history" in response.json()["detail"]


def test_earliest_rate_comes_from_the_loaded_history(seeded_rates: list[RateChange]) -> None:
    seeded_rates.insert(0, RateChange(effective_from=date(2018, 1, 1), mclr=Decimal("0.0900")))
    response = client.post("/v1/triage", json={**REQUEST, "first_payment_on": "2019-01-01"})
    assert response.status_code == 200


def test_rate_history_is_read_from_the_database(db_session: Session) -> None:
    db_session.add(
        MclrRate(effective_from=date(1996, 1, 1), annual_rate=Decimal("0.0900"), source="t")
    )
    db_session.flush()
    assert RateChange(date(1996, 1, 1), Decimal("0.0900")) in get_rate_changes(db_session)
```

(`REQUEST` and `client` already exist in that file. The existing
`test_payment_before_known_rate_history_is_rejected` keeps passing because the
seeded history starts 2020-01-01.)

- [ ] **Step 4: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/api -v`
Expected: the 503 and earliest-rate tests FAIL (the route still uses `_RATES`)

- [ ] **Step 5: Update `apps/api/main.py`**

Delete `_RATES` and `EARLIEST_KNOWN_RATE_DATE` and the comment above them, and
remove the now-unused `RateChange` import only if nothing else uses it (the new
route signature does). Add:

```python
from typing import Annotated

from fastapi import Depends

from apps.api.deps import get_rate_changes
```

Replace the `triage` function's signature and opening checks with:

```python
@app.post("/v1/triage", response_model=TriageResponse)
def triage(
    request: TriageRequest,
    rates: Annotated[list[RateChange], Depends(get_rate_changes)],
) -> TriageResponse:
    if not rates:
        raise HTTPException(
            status_code=503,
            detail="Interest rate history has not been loaded yet. Please try again later.",
        )
    earliest = min(rate.effective_from for rate in rates)
    if request.first_payment_on < earliest:
        raise HTTPException(
            status_code=422,
            detail=(
                "We do not yet have SBI MCLR history before "
                f"{earliest.isoformat()}, so we cannot estimate interest "
                f"for a payment made on {request.first_payment_on.isoformat()}. Your case "
                "may still be valid — please contact us."
            ),
        )

    result = run_triage(
        TriageInput(**request.model_dump()),
        rates=rates,
        spread=settings.interest_spread_over_mclr,
    )
```

Leave the response construction below it unchanged.

- [ ] **Step 6: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass

- [ ] **Step 7: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add apps/api tests/api
git commit -m "feat: triage reads MCLR history from the database"
```

---

### Task 6: Never echo internal error text to the public

The `ValueError` handler returned core messages verbatim. Log them; show a safe
message. Routes that want a specific message raise `HTTPException` themselves.

**Files:**
- Modify: `apps/api/main.py`
- Test: `tests/api/test_triage_endpoint.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/api/test_triage_endpoint.py` (move the new imports to the top of
the file):

```python
import logging

import pytest

from apps.api.main import GENERIC_UNPROCESSABLE


def test_domain_errors_are_logged_not_echoed(
    seeded_rates: list[RateChange], caplog: pytest.LogCaptureFixture
) -> None:
    seeded_rates.append(seeded_rates[0])  # duplicate date: the interest engine refuses it
    with caplog.at_level(logging.WARNING, logger="rera.api"):
        response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 422
    assert response.json() == {"detail": GENERIC_UNPROCESSABLE}
    assert "duplicate" not in response.text
    assert "duplicate" in caplog.text
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/api/test_triage_endpoint.py -k logged -v`
Expected: FAIL — `ImportError: cannot import name 'GENERIC_UNPROCESSABLE'`

- [ ] **Step 3: Replace the handler in `apps/api/main.py`**

```python
import logging

logger = logging.getLogger("rera.api")

GENERIC_UNPROCESSABLE = (
    "We could not process these details. Please check the dates and amounts you entered."
)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    logger.warning(
        "rejected by domain validation: %s %s: %s", request.method, request.url.path, exc
    )
    return JSONResponse(status_code=422, content={"detail": GENERIC_UNPROCESSABLE})
```

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add apps/api/main.py tests/api/test_triage_endpoint.py
git commit -m "fix: log domain errors instead of returning their text"
```

---

### Task 7: Accounts schema

**Files:**
- Create: `packages/core/accounts/__init__.py`, `packages/core/accounts/models.py`
- Modify: `packages/core/models.py`
- Create: `alembic/versions/0003_accounts.py` (autogenerated)
- Test: `tests/core/accounts/__init__.py`, `tests/core/accounts/test_models.py`

- [ ] **Step 1: Write the failing test**

Create empty `tests/core/accounts/__init__.py`, then `tests/core/accounts/test_models.py`:

```python
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, OtpChallenge, User

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _phone() -> str:
    return "+919" + f"{uuid.uuid4().int % 10**9:09d}"


def test_user_with_a_phone_is_stored(db_session: Session) -> None:
    user = User(id=uuid.uuid4(), phone_e164=_phone())
    db_session.add(user)
    db_session.flush()
    assert db_session.get(User, user.id) is not None
    assert user.created_at is not None


def test_user_needs_a_phone_or_an_email(db_session: Session) -> None:
    db_session.add(User(id=uuid.uuid4()))
    with pytest.raises(IntegrityError, match="has_contact"):
        db_session.flush()


def test_phone_is_unique(db_session: Session) -> None:
    phone = _phone()
    db_session.add(User(id=uuid.uuid4(), phone_e164=phone))
    db_session.flush()
    db_session.add(User(id=uuid.uuid4(), phone_e164=phone))
    with pytest.raises(IntegrityError, match="uq_users_phone_e164"):
        db_session.flush()


def test_challenge_channel_is_constrained(db_session: Session) -> None:
    db_session.add(
        OtpChallenge(
            id=uuid.uuid4(),
            channel="pigeon",
            destination="x@example.com",
            code_hash="0" * 64,
            expires_at=NOW + timedelta(minutes=10),
            created_at=NOW,
        )
    )
    with pytest.raises(IntegrityError, match="known_channel"):
        db_session.flush()


def test_session_token_hash_is_unique(db_session: Session) -> None:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com")
    db_session.add(user)
    db_session.flush()
    for _ in range(2):
        db_session.add(
            AuthSession(
                id=uuid.uuid4(),
                user_id=user.id,
                token_hash="a" * 64,
                created_at=NOW,
                expires_at=NOW + timedelta(days=30),
            )
        )
    with pytest.raises(IntegrityError, match="uq_auth_sessions_token_hash"):
        db_session.flush()
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/accounts -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.accounts'`

- [ ] **Step 3: Write `packages/core/accounts/models.py`**

```python
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base

CHANNELS = ("sms", "email")


class User(Base):
    """A homebuyer. Identified by a verified phone number, email, or both."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("phone_e164 IS NOT NULL OR email IS NOT NULL", name="has_contact"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    phone_e164: Mapped[str | None] = mapped_column(String(16), unique=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OtpChallenge(Base):
    """One issued one-time code. Only a keyed hash of the code is stored."""

    __tablename__ = "otp_challenges"
    __table_args__ = (
        CheckConstraint(
            "channel IN (" + ", ".join(f"'{c}'" for c in CHANNELS) + ")",
            name="known_channel",
        ),
        CheckConstraint("attempts >= 0", name="non_negative_attempts"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    channel: Mapped[str] = mapped_column(String(8))
    destination: Mapped[str] = mapped_column(String(254), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    """A signed-in session. Only a SHA-256 of the bearer token is stored."""

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

Create empty `packages/core/accounts/__init__.py`.

- [ ] **Step 4: Register the models**

Add to `packages/core/models.py`:

```python
from packages.core.accounts import models as accounts_models  # noqa: F401
```

- [ ] **Step 5: Generate and apply the migration**

Run: `.venv/bin/alembic revision --autogenerate --rev-id 0003 -m "accounts"`
Inspect it: it creates only `users`, `otp_challenges`, `auth_sessions` with the
constraints above, and `downgrade()` drops those three tables (sessions first).
Then: `.venv/bin/ruff check --fix . && .venv/bin/ruff format .`
Then: `.venv/bin/alembic upgrade head && .venv/bin/alembic check`
Expected: `No new upgrade operations detected.`
Then: `.venv/bin/alembic downgrade 0002 && .venv/bin/alembic upgrade head`
Expected: both succeed

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/accounts -v`
Expected: 5 passed

- [ ] **Step 7: Commit**

```bash
.venv/bin/mypy packages apps
git add packages/core/accounts packages/core/models.py alembic/versions tests/core/accounts
git commit -m "feat: add users, OTP challenges, and sessions"
```

---

### Task 8: Normalise phone numbers and emails

One canonical form per person, so `98200 12345`, `+91 98200-12345`, and
`09820012345` are the same account.

**Files:**
- Create: `packages/core/accounts/identifiers.py`
- Test: `tests/core/accounts/test_identifiers.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/accounts/test_identifiers.py`:

```python
import pytest

from packages.core.accounts.identifiers import (
    InvalidIdentifier,
    normalize_email,
    normalize_indian_mobile,
)


@pytest.mark.parametrize(
    "raw",
    [
        "9820012345",
        "98200 12345",
        "+91 98200-12345",
        "+919820012345",
        "919820012345",
        "09820012345",
        "0091 9820012345",
        "(+91) 98200 12345",
    ],
)
def test_indian_mobile_forms_normalise_to_e164(raw: str) -> None:
    assert normalize_indian_mobile(raw) == "+919820012345"


@pytest.mark.parametrize(
    "raw",
    ["5820012345", "982001234", "98200123456", "+1 415 555 0100", "abcdefghij", ""],
)
def test_invalid_mobiles_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidIdentifier, match="10-digit Indian mobile"):
        normalize_indian_mobile(raw)


def test_email_is_trimmed_and_lowercased() -> None:
    assert normalize_email("  Buyer.Name@Example.COM ") == "buyer.name@example.com"


@pytest.mark.parametrize("raw", ["", "no-at-sign", "a@b", "two@@example.com", "a b@example.com"])
def test_invalid_emails_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidIdentifier, match="valid email"):
        normalize_email(raw)


def test_overlong_email_is_rejected() -> None:
    with pytest.raises(InvalidIdentifier):
        normalize_email("a" * 250 + "@example.com")
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_identifiers.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/accounts/identifiers.py`**

```python
import re

_INDIAN_MOBILE = re.compile(r"[6-9]\d{9}")
_SEPARATORS = re.compile(r"[\s\-().]")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class InvalidIdentifier(ValueError):
    """A phone number or email that cannot identify an account."""


def normalize_indian_mobile(raw: str) -> str:
    """Return an Indian mobile number in E.164 form (+91XXXXXXXXXX)."""
    digits = _SEPARATORS.sub("", raw)
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("0091"):
        digits = digits[4:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not _INDIAN_MOBILE.fullmatch(digits):
        raise InvalidIdentifier("enter a 10-digit Indian mobile number")
    return "+91" + digits


def normalize_email(raw: str) -> str:
    """Return a trimmed, lowercased email address."""
    value = raw.strip().lower()
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise InvalidIdentifier("enter a valid email address")
    return value
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_identifiers.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/accounts/identifiers.py tests/core/accounts/test_identifiers.py
git commit -m "feat: normalise Indian mobile numbers and emails"
```

---

### Task 9: One-time codes

Codes are 6 digits from `secrets`, stored only as an HMAC keyed by the server
secret and bound to the challenge id — a database leak alone cannot be
brute-forced offline. Ten-minute expiry, five attempts, three requests per
destination per fifteen minutes.

**Files:**
- Create: `packages/core/accounts/otp.py`
- Test: `tests/core/accounts/test_otp.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/accounts/test_otp.py`:

```python
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from packages.core.accounts.models import OtpChallenge
from packages.core.accounts.otp import (
    MAX_ATTEMPTS,
    MAX_CHALLENGES_PER_WINDOW,
    OTP_TTL,
    Channel,
    InvalidCode,
    TooManyRequests,
    VerifiedIdentity,
    hash_code,
    request_otp,
    verify_otp,
)

SECRET = b"test-secret"
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, str]] = []

    def send(self, channel: Channel, destination: str, code: str) -> None:
        self.sent.append((channel, destination, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][2]


def _email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def _issue(session: Session, sender: RecordingSender, destination: str, now: datetime = NOW) -> uuid.UUID:
    return request_otp(
        session, channel="email", destination=destination, secret=SECRET, sender=sender, now=now
    )


def test_request_sends_a_six_digit_code_and_stores_only_a_hash(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    code = sender.last_code
    assert len(code) == 6 and code.isdigit()
    stored = db_session.get(OtpChallenge, challenge_id)
    assert stored is not None
    assert code not in stored.code_hash
    assert stored.code_hash == hash_code(code, secret=SECRET, challenge_id=challenge_id)
    assert stored.expires_at == NOW + OTP_TTL


def test_correct_code_verifies_once(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    challenge_id = _issue(db_session, sender, destination)
    identity = verify_otp(
        db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
    )
    assert identity == VerifiedIdentity(channel="email", destination=destination)
    with pytest.raises(InvalidCode):
        verify_otp(
            db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
        )


def test_wrong_code_counts_an_attempt(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    wrong = "000000" if sender.last_code != "000000" else "111111"
    with pytest.raises(InvalidCode):
        verify_otp(db_session, challenge_id=challenge_id, code=wrong, secret=SECRET, now=NOW)
    stored = db_session.get(OtpChallenge, challenge_id)
    assert stored is not None
    assert stored.attempts == 1


def test_attempts_are_capped_even_for_the_right_code(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    wrong = "000000" if sender.last_code != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(InvalidCode):
            verify_otp(db_session, challenge_id=challenge_id, code=wrong, secret=SECRET, now=NOW)
    with pytest.raises(InvalidCode, match="too many attempts"):
        verify_otp(
            db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
        )


def test_expired_code_is_rejected(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    with pytest.raises(InvalidCode):
        verify_otp(
            db_session,
            challenge_id=challenge_id,
            code=sender.last_code,
            secret=SECRET,
            now=NOW + OTP_TTL,
        )


def test_unknown_challenge_is_rejected(db_session: Session) -> None:
    with pytest.raises(InvalidCode):
        verify_otp(db_session, challenge_id=uuid.uuid4(), code="123456", secret=SECRET, now=NOW)


def test_requests_are_rate_limited_per_destination(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    for i in range(MAX_CHALLENGES_PER_WINDOW):
        _issue(db_session, sender, destination, now=NOW + timedelta(minutes=i))
    with pytest.raises(TooManyRequests):
        _issue(db_session, sender, destination, now=NOW + timedelta(minutes=5))
    _issue(db_session, sender, _email(), now=NOW + timedelta(minutes=5))  # others unaffected
    _issue(db_session, sender, destination, now=NOW + timedelta(minutes=20))  # window passed


def test_hash_is_bound_to_the_challenge_and_the_secret() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert hash_code("123456", secret=SECRET, challenge_id=a) == hash_code(
        "123456", secret=SECRET, challenge_id=a
    )
    assert hash_code("123456", secret=SECRET, challenge_id=a) != hash_code(
        "123456", secret=SECRET, challenge_id=b
    )
    assert hash_code("123456", secret=SECRET, challenge_id=a) != hash_code(
        "123456", secret=b"other", challenge_id=a
    )
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_otp.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/accounts/otp.py`**

```python
import hashlib
import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.accounts.models import OtpChallenge

logger = logging.getLogger("rera.accounts")

Channel = Literal["sms", "email"]

OTP_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
MAX_CHALLENGES_PER_WINDOW = 3
CHALLENGE_WINDOW = timedelta(minutes=15)


class OtpError(ValueError):
    """Base class for one-time-code failures."""


class TooManyRequests(OtpError):
    pass


class InvalidCode(OtpError):
    pass


@dataclass(frozen=True)
class VerifiedIdentity:
    channel: Channel
    destination: str


class OtpSender(Protocol):
    def send(self, channel: Channel, destination: str, code: str) -> None: ...


class ConsoleOtpSender:
    """Development only: writes the code to the log instead of sending it."""

    def send(self, channel: Channel, destination: str, code: str) -> None:
        logger.warning("DEV OTP for %s via %s: %s", destination, channel, code)


def hash_code(code: str, *, secret: bytes, challenge_id: uuid.UUID) -> str:
    message = f"{challenge_id}:{code}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def request_otp(
    session: Session,
    *,
    channel: Channel,
    destination: str,
    secret: bytes,
    sender: OtpSender,
    now: datetime,
) -> uuid.UUID:
    """Issue a code for an already-normalised destination and send it."""
    recent = session.scalar(
        select(func.count())
        .select_from(OtpChallenge)
        .where(
            OtpChallenge.destination == destination,
            OtpChallenge.created_at > now - CHALLENGE_WINDOW,
        )
    )
    if (recent or 0) >= MAX_CHALLENGES_PER_WINDOW:
        raise TooManyRequests("too many codes requested; please try again later")

    challenge_id = uuid.uuid4()
    code = f"{secrets.randbelow(10**6):06d}"
    session.add(
        OtpChallenge(
            id=challenge_id,
            channel=channel,
            destination=destination,
            code_hash=hash_code(code, secret=secret, challenge_id=challenge_id),
            expires_at=now + OTP_TTL,
            attempts=0,
            created_at=now,
        )
    )
    session.flush()
    sender.send(channel, destination, code)
    return challenge_id


def verify_otp(
    session: Session,
    *,
    challenge_id: uuid.UUID,
    code: str,
    secret: bytes,
    now: datetime,
) -> VerifiedIdentity:
    """Consume a challenge if `code` matches.

    A wrong code increments the attempt counter before `InvalidCode` is raised.
    The caller must COMMIT even when `InvalidCode` is raised, or failed attempts
    are not counted.
    """
    challenge = session.get(OtpChallenge, challenge_id, with_for_update=True)
    if challenge is None or challenge.consumed_at is not None or challenge.expires_at <= now:
        raise InvalidCode("this code is invalid or has expired")
    if challenge.attempts >= MAX_ATTEMPTS:
        raise InvalidCode("too many attempts; please request a new code")

    challenge.attempts += 1
    expected = hash_code(code, secret=secret, challenge_id=challenge.id)
    if not hmac.compare_digest(challenge.code_hash, expected):
        session.flush()
        raise InvalidCode("this code is invalid or has expired")

    challenge.consumed_at = now
    session.flush()
    channel: Channel = "sms" if challenge.channel == "sms" else "email"
    return VerifiedIdentity(channel=channel, destination=challenge.destination)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_otp.py -v`
Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/accounts/otp.py tests/core/accounts/test_otp.py
git commit -m "feat: issue and verify rate-limited one-time codes"
```

---

### Task 10: Sessions and the sign-in API

**Files:**
- Create: `packages/core/accounts/users.py`, `packages/core/accounts/sessions.py`
- Create: `apps/api/routes/__init__.py`, `apps/api/routes/auth.py`
- Modify: `apps/api/deps.py`, `apps/api/main.py`, `tests/api/conftest.py`
- Test: `tests/core/accounts/test_sessions.py`, `tests/api/test_auth.py`

- [ ] **Step 1: Write the failing core test**

Create `tests/core/accounts/test_sessions.py`:

```python
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, User
from packages.core.accounts.sessions import create_session, resolve_session, revoke_session
from packages.core.accounts.users import get_or_create_user

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def test_get_or_create_user_is_idempotent(db_session: Session) -> None:
    destination = _email()
    first = get_or_create_user(db_session, channel="email", destination=destination)
    second = get_or_create_user(db_session, channel="email", destination=destination)
    assert first.id == second.id
    assert first.email == destination and first.phone_e164 is None


def test_sms_identity_creates_a_phone_user(db_session: Session) -> None:
    phone = "+919" + f"{uuid.uuid4().int % 10**9:09d}"
    user = get_or_create_user(db_session, channel="sms", destination=phone)
    assert user.phone_e164 == phone and user.email is None


def test_session_token_resolves_to_its_user(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW)
    resolved = resolve_session(db_session, token=token, now=NOW)
    assert resolved is not None and resolved.id == user.id


def test_only_a_hash_of_the_token_is_stored(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW)
    stored = db_session.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).one()
    assert token not in stored.token_hash
    assert len(stored.token_hash) == 64


def test_unknown_expired_and_revoked_tokens_do_not_resolve(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW, ttl=timedelta(days=1))
    assert resolve_session(db_session, token="not-a-real-token", now=NOW) is None
    assert resolve_session(db_session, token=token, now=NOW + timedelta(days=1)) is None
    revoke_session(db_session, token=token, now=NOW)
    assert resolve_session(db_session, token=token, now=NOW) is None


def test_revoking_an_unknown_token_is_harmless(db_session: Session) -> None:
    revoke_session(db_session, token="nothing", now=NOW)


def test_user_lookup_returns_the_right_type(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    assert isinstance(user, User)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_sessions.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/accounts/users.py`**

```python
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.accounts.otp import Channel


def get_or_create_user(session: Session, *, channel: Channel, destination: str) -> User:
    """Return the account for a verified, normalised identity, creating it if new."""
    column = User.phone_e164 if channel == "sms" else User.email
    existing = session.scalar(select(User).where(column == destination))
    if existing is not None:
        return existing

    user = User(
        id=uuid.uuid4(),
        phone_e164=destination if channel == "sms" else None,
        email=destination if channel == "email" else None,
    )
    try:
        with session.begin_nested():
            session.add(user)
    except IntegrityError:
        # Another request created the same account between our check and insert.
        raced = session.scalar(select(User).where(column == destination))
        if raced is None:
            raise
        return raced
    return user
```

- [ ] **Step 4: Write `packages/core/accounts/sessions.py`**

```python
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, User

SESSION_TTL = timedelta(days=30)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(
    session: Session, *, user: User, now: datetime, ttl: timedelta = SESSION_TTL
) -> str:
    """Return a new bearer token. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    session.add(
        AuthSession(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=_hash(token),
            created_at=now,
            expires_at=now + ttl,
        )
    )
    session.flush()
    return token


def resolve_session(session: Session, *, token: str, now: datetime) -> User | None:
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    return session.get(User, row.user_id)


def revoke_session(session: Session, *, token: str, now: datetime) -> None:
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    if row is not None and row.revoked_at is None:
        row.revoked_at = now
        session.flush()
```

- [ ] **Step 5: Run the core tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/accounts/test_sessions.py -v`
Expected: 7 passed

- [ ] **Step 6: Add auth dependencies to `apps/api/deps.py`**

Append:

```python
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from packages.core.accounts.models import User
from packages.core.accounts.otp import ConsoleOtpSender, OtpSender
from packages.core.accounts.sessions import resolve_session
from packages.core.clock import utcnow

_bearer = HTTPBearer(auto_error=False)

_UNAUTHENTICATED = HTTPException(
    status_code=401,
    detail="Please sign in.",
    headers={"WWW-Authenticate": "Bearer"},
)


def bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise _UNAUTHENTICATED
    return credentials.credentials


def current_user(session: SessionDep, token: Annotated[str, Depends(bearer_token)]) -> User:
    user = resolve_session(session, token=token, now=utcnow())
    if user is None:
        raise _UNAUTHENTICATED
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def get_otp_sender() -> OtpSender:
    return ConsoleOtpSender()
```

(Move the new imports to the top of the file.)

- [ ] **Step 7: Write `apps/api/routes/auth.py`**

```python
import uuid
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from apps.api.deps import CurrentUser, SessionDep, bearer_token, get_otp_sender
from packages.core.accounts.identifiers import (
    InvalidIdentifier,
    normalize_email,
    normalize_indian_mobile,
)
from packages.core.accounts.otp import (
    OTP_TTL,
    InvalidCode,
    OtpSender,
    TooManyRequests,
    request_otp,
    verify_otp,
)
from packages.core.accounts.sessions import create_session, revoke_session
from packages.core.accounts.users import get_or_create_user
from packages.core.clock import utcnow
from packages.core.settings import settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])


class OtpRequestBody(BaseModel):
    channel: Literal["sms", "email"]
    identifier: str = Field(min_length=3, max_length=254)


class OtpRequestResponse(BaseModel):
    challenge_id: uuid.UUID
    expires_in_seconds: int


class OtpVerifyBody(BaseModel):
    challenge_id: uuid.UUID
    code: str = Field(pattern=r"^\d{6}$")


class SessionResponse(BaseModel):
    token: str
    user_id: uuid.UUID
    expires_in_seconds: int


class MeResponse(BaseModel):
    user_id: uuid.UUID
    phone: str | None
    email: str | None


def _secret() -> bytes:
    return settings.otp_secret.get_secret_value().encode()


@router.post("/otp/request", status_code=202, response_model=OtpRequestResponse)
def request_code(
    body: OtpRequestBody,
    session: SessionDep,
    sender: Annotated[OtpSender, Depends(get_otp_sender)],
) -> OtpRequestResponse:
    try:
        destination = (
            normalize_indian_mobile(body.identifier)
            if body.channel == "sms"
            else normalize_email(body.identifier)
        )
    except InvalidIdentifier as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    try:
        challenge_id = request_otp(
            session,
            channel=body.channel,
            destination=destination,
            secret=_secret(),
            sender=sender,
            now=utcnow(),
        )
    except TooManyRequests as err:
        raise HTTPException(status_code=429, detail=str(err)) from err
    session.commit()
    return OtpRequestResponse(
        challenge_id=challenge_id, expires_in_seconds=int(OTP_TTL.total_seconds())
    )


@router.post("/otp/verify", response_model=SessionResponse)
def verify_code(body: OtpVerifyBody, session: SessionDep) -> SessionResponse:
    now = utcnow()
    try:
        identity = verify_otp(
            session, challenge_id=body.challenge_id, code=body.code, secret=_secret(), now=now
        )
    except InvalidCode as err:
        session.commit()  # keep the failed attempt on record
        raise HTTPException(status_code=400, detail=str(err)) from err
    user = get_or_create_user(session, channel=identity.channel, destination=identity.destination)
    ttl = timedelta(days=settings.session_ttl_days)
    token = create_session(session, user=user, now=now, ttl=ttl)
    session.commit()
    return SessionResponse(
        token=token, user_id=user.id, expires_in_seconds=int(ttl.total_seconds())
    )


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser) -> MeResponse:
    return MeResponse(user_id=user.id, phone=user.phone_e164, email=user.email)


@router.post("/logout", status_code=204)
def logout(session: SessionDep, token: Annotated[str, Depends(bearer_token)]) -> Response:
    revoke_session(session, token=token, now=utcnow())
    session.commit()
    return Response(status_code=204)
```

Create empty `apps/api/routes/__init__.py`, and in `apps/api/main.py` add
`from apps.api.routes.auth import router as auth_router` and, after `app` is
created, `app.include_router(auth_router)`.

- [ ] **Step 8: Add API fixtures**

Append to `tests/api/conftest.py`:

```python
from sqlalchemy.orm import Session

from apps.api.deps import get_otp_sender, get_session
from packages.core.accounts.otp import Channel


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, str]] = []

    def send(self, channel: Channel, destination: str, code: str) -> None:
        self.sent.append((channel, destination, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][2]


@pytest.fixture
def api_session(db_session: Session) -> Iterator[Session]:
    """Route handlers share the rolled-back test session."""

    def _override() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_session] = _override
    yield db_session
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture
def otp_outbox() -> Iterator[RecordingSender]:
    sender = RecordingSender()
    app.dependency_overrides[get_otp_sender] = lambda: sender
    yield sender
    app.dependency_overrides.pop(get_otp_sender, None)
```

- [ ] **Step 9: Write the failing API test**

Create `tests/api/test_auth.py`:

```python
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.main import app
from tests.api.conftest import RecordingSender

client = TestClient(app)


def _email() -> str:
    return f"{uuid.uuid4().hex}@Example.com"


def _sign_in(outbox: RecordingSender, identifier: str, channel: str = "email") -> str:
    requested = client.post(
        "/v1/auth/otp/request", json={"channel": channel, "identifier": identifier}
    )
    assert requested.status_code == 202
    verified = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": requested.json()["challenge_id"], "code": outbox.last_code},
    )
    assert verified.status_code == 200
    return str(verified.json()["token"])


def test_email_sign_in_flow(api_session: Session, otp_outbox: RecordingSender) -> None:
    identifier = _email()
    token = _sign_in(otp_outbox, identifier)
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == identifier.lower()


def test_phone_sign_in_normalises_the_number(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    digits = f"9{uuid.uuid4().int % 10**9:09d}"
    token = _sign_in(otp_outbox, f"+91 {digits[:5]} {digits[5:]}", channel="sms")
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["phone"] == f"+91{digits}"


def test_signing_in_twice_reaches_the_same_account(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    identifier = _email()
    first = _sign_in(otp_outbox, identifier)
    second = _sign_in(otp_outbox, identifier)
    ids = {
        client.get("/v1/auth/me", headers={"Authorization": f"Bearer {t}"}).json()["user_id"]
        for t in (first, second)
    }
    assert len(ids) == 1


def test_wrong_code_is_rejected_and_counted(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    requested = client.post(
        "/v1/auth/otp/request", json={"channel": "email", "identifier": _email()}
    )
    wrong = "000000" if otp_outbox.last_code != "000000" else "111111"
    response = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": requested.json()["challenge_id"], "code": wrong},
    )
    assert response.status_code == 400


def test_invalid_identifier_is_422(api_session: Session, otp_outbox: RecordingSender) -> None:
    response = client.post(
        "/v1/auth/otp/request", json={"channel": "sms", "identifier": "12345"}
    )
    assert response.status_code == 422
    assert "Indian mobile" in response.json()["detail"]
    assert otp_outbox.sent == []


def test_rate_limit_is_429(api_session: Session, otp_outbox: RecordingSender) -> None:
    identifier = _email()
    codes = [
        client.post(
            "/v1/auth/otp/request", json={"channel": "email", "identifier": identifier}
        ).status_code
        for _ in range(4)
    ]
    assert codes == [202, 202, 202, 429]


def test_logout_revokes_the_token(api_session: Session, otp_outbox: RecordingSender) -> None:
    token = _sign_in(otp_outbox, _email())
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/v1/auth/me", headers=headers).status_code == 401


def test_me_requires_a_token(api_session: Session) -> None:
    assert client.get("/v1/auth/me").status_code == 401
    bad = client.get("/v1/auth/me", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401
```

- [ ] **Step 10: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/api/test_auth.py -v && .venv/bin/python -m pytest -q`
Expected: 8 passed; full suite passes

- [ ] **Step 11: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/accounts apps/api tests/core/accounts tests/api
git commit -m "feat: sign in with a one-time code and bearer sessions"
```

---

### Task 11: Envelope encryption

Each case has its own 256-bit data key (DEK), stored only in wrapped form under
the master key (KEK). Blobs are AES-256-GCM with a versioned header, and the
associated data binds each ciphertext to its purpose and owner — a document blob
copied onto another document's key fails to decrypt.

**Files:**
- Create: `packages/core/storage/__init__.py`, `packages/core/storage/crypto.py`
- Test: `tests/core/storage/__init__.py`, `tests/core/storage/test_crypto.py`

- [ ] **Step 1: Write the failing test**

Create empty `tests/core/storage/__init__.py`, then `tests/core/storage/test_crypto.py`:

```python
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
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/storage -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/storage/crypto.py`**

```python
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
```

Create empty `packages/core/storage/__init__.py`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/storage -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/storage tests/core/storage
git commit -m "feat: add AES-256-GCM envelope encryption"
```

---

### Task 12: Cases and documents schema

**Files:**
- Create: `packages/core/intake/__init__.py`, `packages/core/intake/models.py`
- Modify: `packages/core/models.py`
- Create: `alembic/versions/0004_cases_and_documents.py` (autogenerated)
- Test: `tests/core/intake/__init__.py`, `tests/core/intake/test_models.py`

- [ ] **Step 1: Write the failing test**

Create empty `tests/core/intake/__init__.py`, then `tests/core/intake/test_models.py`:

```python
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case, Document, DocumentAccess

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _user(session: Session) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com")
    session.add(user)
    session.flush()
    return user


def _case(session: Session, user: User) -> Case:
    case = Case(
        id=uuid.uuid4(),
        user_id=user.id,
        title="Delayed flat",
        wrapped_dek=b"\x00" * 64,
        kek_id="v1",
    )
    session.add(case)
    session.flush()
    return case


def _document(case: Case, user: User, sha: str = "a" * 64, **overrides: object) -> Document:
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "case_id": case.id,
        "uploaded_by": user.id,
        "original_filename": "agreement.pdf",
        "kind": "pdf",
        "media_type": "application/pdf",
        "size_bytes": 1024,
        "sha256": sha,
        "storage_key": f"cases/{case.id}/documents/{uuid.uuid4()}",
        "scanner": "clamd",
        "scanned_at": NOW,
    }
    fields.update(overrides)
    return Document(**fields)


def test_document_is_stored_pending_processing(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.refresh(document)
    assert document.processing_status == "pending"
    assert document.uploaded_at is not None


def test_same_file_twice_in_one_case_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    db_session.add_all([_document(case, user), _document(case, user)])
    with pytest.raises(IntegrityError, match="uq_documents_case_id"):
        db_session.flush()


def test_same_file_in_different_cases_is_allowed(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add_all(
        [_document(_case(db_session, user), user), _document(_case(db_session, user), user)]
    )
    db_session.flush()


def test_unknown_kind_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add(_document(_case(db_session, user), user, kind="spreadsheet"))
    with pytest.raises(IntegrityError, match="known_kind"):
        db_session.flush()


def test_empty_document_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add(_document(_case(db_session, user), user, size_bytes=0))
    with pytest.raises(IntegrityError, match="non_empty"):
        db_session.flush()


def test_deleting_a_case_deletes_its_documents_and_access_log(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="upload"))
    db_session.flush()

    db_session.execute(delete(Case).where(Case.id == case.id))
    db_session.expire_all()
    assert db_session.scalar(select(Document).where(Document.id == document.id)) is None
    assert (
        db_session.scalar(select(DocumentAccess).where(DocumentAccess.document_id == document.id))
        is None
    )


def test_access_action_is_constrained(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="share"))
    with pytest.raises(IntegrityError, match="known_action"):
        db_session.flush()
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/intake -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/intake/models.py`**

```python
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    LargeBinary,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base

DOCUMENT_KINDS = ("pdf", "image", "whatsapp_export", "email", "text")
PROCESSING_STATUSES = ("pending", "processing", "done", "failed")
ACCESS_ACTIONS = ("upload", "download")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class Case(Base):
    """A homebuyer's matter. Holds the wrapped data key for its documents."""

    __tablename__ = "cases"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    rera_no: Mapped[str | None] = mapped_column(String(32))
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    kek_id: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Document(Base):
    """One uploaded file. Only files that passed the virus scan are recorded."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("case_id", "sha256"),
        CheckConstraint(_one_of("kind", DOCUMENT_KINDS), name="known_kind"),
        CheckConstraint(
            _one_of("processing_status", PROCESSING_STATUSES), name="known_processing_status"
        ),
        CheckConstraint("size_bytes > 0", name="non_empty"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_is_hex"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), index=True
    )
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    original_filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))
    media_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(512), unique=True)
    scanner: Mapped[str] = mapped_column(String(64))
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processing_status: Mapped[str] = mapped_column(String(16), server_default="pending")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DocumentAccess(Base):
    """Audit trail: every upload and download of a document."""

    __tablename__ = "document_access_log"
    __table_args__ = (CheckConstraint(_one_of("action", ACCESS_ACTIONS), name="known_action"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

Create empty `packages/core/intake/__init__.py`.

- [ ] **Step 4: Register the models**

Add to `packages/core/models.py`:

```python
from packages.core.intake import models as intake_models  # noqa: F401
```

- [ ] **Step 5: Generate and apply the migration**

Run: `.venv/bin/alembic revision --autogenerate --rev-id 0004 -m "cases_and_documents"`
Inspect it: creates only `cases`, `documents`, `document_access_log`, with the
unique constraint `uq_documents_case_id`, the four `ck_documents_*` checks,
`ck_document_access_log_known_action`, and `ON DELETE CASCADE` foreign keys.
Then: `.venv/bin/ruff check --fix . && .venv/bin/ruff format .`
Then: `.venv/bin/alembic upgrade head && .venv/bin/alembic check`
Then: `.venv/bin/alembic downgrade 0003 && .venv/bin/alembic upgrade head`
Expected: all succeed; `No new upgrade operations detected.`

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/intake -v`
Expected: 7 passed

- [ ] **Step 7: Commit**

```bash
.venv/bin/mypy packages apps
git add packages/core/intake packages/core/models.py alembic/versions tests/core/intake
git commit -m "feat: add cases, documents, and the document access log"
```

---

### Task 13: Blob storage

One interface, two implementations: S3 (Cloudflare R2 in production, SeaweedFS
locally) and in-memory for tests. S3 behaviour is tested against `moto`.

**Files:**
- Create: `packages/core/storage/blobstore.py`, `packages/core/storage/cli.py`
- Test: `tests/core/storage/test_blobstore.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/storage/test_blobstore.py`:

```python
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
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/storage/test_blobstore.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/storage/blobstore.py`**

```python
from typing import Any, Protocol

import boto3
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
```

- [ ] **Step 4: Write `packages/core/storage/cli.py`**

```python
"""Storage commands for local development.

    python -m packages.core.storage.cli ensure-bucket
"""

import argparse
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

    S3BlobStore.from_settings(settings).ensure_bucket()
    print(f"bucket ready: {settings.s3_bucket}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/storage/test_blobstore.py -v`
Expected: 9 passed (4 behaviours × 2 stores, plus `ensure_bucket`)

- [ ] **Step 6: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/storage tests/core/storage/test_blobstore.py
git commit -m "feat: add S3 and in-memory blob stores"
```

---

### Task 14: Virus scanning

A small `clamd` client speaking the INSTREAM protocol (verified against a real
ClamAV: `stream: OK` / `stream: <name> FOUND`). It fails closed: any error means
the upload is refused, never stored unscanned.

**Files:**
- Create: `packages/core/storage/scanner.py`
- Test: `tests/core/storage/test_scanner.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/storage/test_scanner.py`:

```python
import socket
import socketserver
import struct
import threading
from collections.abc import Iterator

import pytest

from packages.core.storage.scanner import ClamdScanner, ScanError, ScanResult

EICAR_MARKER = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("client closed early")
        data += chunk
    return data


class FakeClamd(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        command = b""
        while not command.endswith(b"\0"):
            command += _recv_exact(self.request, 1)
        payload = bytearray()
        while True:
            (size,) = struct.unpack("!L", _recv_exact(self.request, 4))
            if size == 0:
                break
            payload += _recv_exact(self.request, size)
        server = self.server
        server.commands.append(command)  # type: ignore[attr-defined]
        server.payloads.append(bytes(payload))  # type: ignore[attr-defined]
        if payload == b"TRIGGER-ERROR":
            reply = b"INSTREAM size limit exceeded. ERROR\0"
        elif EICAR_MARKER in payload:
            reply = b"stream: Eicar-Test-Signature FOUND\0"
        else:
            reply = b"stream: OK\0"
        self.request.sendall(reply)


@pytest.fixture
def clamd() -> Iterator[socketserver.ThreadingTCPServer]:
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeClamd)
    server.commands = []  # type: ignore[attr-defined]
    server.payloads = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _scanner(server: socketserver.ThreadingTCPServer, **kwargs: int) -> ClamdScanner:
    host, port = server.server_address[:2]
    return ClamdScanner(host=str(host), port=int(port), **kwargs)


def test_clean_data_is_reported_clean(clamd: socketserver.ThreadingTCPServer) -> None:
    assert _scanner(clamd).scan(b"%PDF-1.7 agreement") == ScanResult(
        clean=True, signature=None, scanner="clamd"
    )
    assert clamd.commands == [b"zINSTREAM\0"]  # type: ignore[attr-defined]


def test_infected_data_names_the_signature(clamd: socketserver.ThreadingTCPServer) -> None:
    result = _scanner(clamd).scan(b"X5O!P%@AP " + EICAR_MARKER)
    assert result == ScanResult(clean=False, signature="Eicar-Test-Signature", scanner="clamd")


def test_data_is_streamed_in_chunks_and_reassembled(
    clamd: socketserver.ThreadingTCPServer,
) -> None:
    data = bytes(range(256)) * 10
    _scanner(clamd, chunk_size=7).scan(data)
    assert clamd.payloads == [data]  # type: ignore[attr-defined]


def test_empty_data_is_scanned(clamd: socketserver.ThreadingTCPServer) -> None:
    assert _scanner(clamd).scan(b"").clean is True


def test_error_reply_raises(clamd: socketserver.ThreadingTCPServer) -> None:
    with pytest.raises(ScanError, match="size limit"):
        _scanner(clamd).scan(b"TRIGGER-ERROR")


def test_unreachable_daemon_raises() -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(ScanError, match="unreachable"):
        ClamdScanner(host="127.0.0.1", port=port, timeout=1.0).scan(b"data")
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/storage/test_scanner.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/storage/scanner.py`**

```python
import socket
import struct
from dataclasses import dataclass
from typing import Protocol

from packages.core.settings import Settings


class ScanError(Exception):
    """The scan could not be completed. Treat the file as unsafe."""


@dataclass(frozen=True)
class ScanResult:
    clean: bool
    signature: str | None
    scanner: str


class Scanner(Protocol):
    def scan(self, data: bytes) -> ScanResult: ...


class ClamdScanner:
    """Client for ClamAV's clamd INSTREAM command."""

    name = "clamd"

    def __init__(
        self, *, host: str, port: int, timeout: float = 30.0, chunk_size: int = 64 * 1024
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        self._address = (host, port)
        self._timeout = timeout
        self._chunk_size = chunk_size

    @classmethod
    def from_settings(cls, settings: Settings) -> "ClamdScanner":
        return cls(host=settings.clamd_host, port=settings.clamd_port)

    def scan(self, data: bytes) -> ScanResult:
        try:
            with socket.create_connection(self._address, timeout=self._timeout) as sock:
                sock.sendall(b"zINSTREAM\0")
                for start in range(0, len(data), self._chunk_size):
                    chunk = data[start : start + self._chunk_size]
                    sock.sendall(struct.pack("!L", len(chunk)) + chunk)
                sock.sendall(struct.pack("!L", 0))
                reply = self._read_reply(sock)
        except OSError as err:
            raise ScanError(f"virus scanner unreachable: {err}") from err
        return self._parse(reply)

    @staticmethod
    def _read_reply(sock: socket.socket) -> str:
        buffer = b""
        while not buffer.endswith(b"\0"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            buffer += chunk
        return buffer.rstrip(b"\0").decode("utf-8", errors="replace").strip()

    def _parse(self, reply: str) -> ScanResult:
        if reply.endswith(" OK"):
            return ScanResult(clean=True, signature=None, scanner=self.name)
        if reply.endswith(" FOUND"):
            signature = reply.removeprefix("stream:").removesuffix("FOUND").strip()
            return ScanResult(clean=False, signature=signature, scanner=self.name)
        raise ScanError(f"virus scanner error: {reply or 'empty reply'}")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/storage/test_scanner.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/storage/scanner.py tests/core/storage/test_scanner.py
git commit -m "feat: scan uploads with clamd, failing closed"
```

---

### Task 15: Detect what a file really is

The type comes from the bytes, not the filename or the browser's claim. A `.pdf`
that is really a Windows executable is refused.

**Files:**
- Create: `packages/core/intake/sniff.py`
- Test: `tests/core/intake/test_sniff.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/intake/test_sniff.py`:

```python
import pytest

from packages.core.intake.sniff import Detected, UnsupportedFile, detect, sanitize_filename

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
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/intake/test_sniff.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: Write `packages/core/intake/sniff.py`**

```python
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_FILENAME = 255

_WHATSAPP_LINE = re.compile(r"^\[?\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}")
_EMAIL_FROM = re.compile(r"(?im)^from:\s")
_EMAIL_OTHER = re.compile(r"(?im)^(subject|date|received|message-id|to):\s")
_HEIC_BRANDS = {b"ftypheic", b"ftypheix", b"ftypheim", b"ftypheis", b"ftypmif1"}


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
    if data.startswith(b"%PDF-"):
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
        stripped = line.lstrip("\ufeff\u200e\u200f").strip()
        if stripped:
            return bool(_WHATSAPP_LINE.match(stripped))
    return False


def sanitize_filename(raw: str) -> str:
    """A display-safe base name: no path, no control characters, <= 255 chars."""
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip()
    if name in {"", ".", ".."}:
        return "upload"
    if len(name) > MAX_FILENAME:
        suffix = PurePosixPath(name).suffix[:16]
        name = name[: MAX_FILENAME - len(suffix)] + suffix
    return name
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/intake/test_sniff.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/intake/sniff.py tests/core/intake/test_sniff.py
git commit -m "feat: detect upload types from content and sanitise filenames"
```

---

### Task 16: Case and upload services

The core of intake: refuse bad files before they are stored, store only
encrypted bytes, record every access, and verify integrity on the way out.

**Files:**
- Create: `packages/core/intake/cases.py`, `packages/core/intake/upload.py`
- Create: `tests/fakes.py`
- Test: `tests/core/intake/test_cases.py`, `tests/core/intake/test_upload.py`

- [ ] **Step 1: Create shared test fakes**

Create `tests/fakes.py`:

```python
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
```

- [ ] **Step 2: Write the failing case tests**

Create `tests/core/intake/test_cases.py`:

```python
import os
import uuid

import pytest
from sqlalchemy.orm import Session

from packages.core.accounts.users import get_or_create_user
from packages.core.intake.cases import (
    InvalidCase,
    create_case,
    get_owned_case,
    list_cases,
    normalize_rera_no,
)
from packages.core.storage.crypto import unwrap_data_key

KEK = os.urandom(32)


def _user(session: Session):  # type: ignore[no-untyped-def]
    return get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )


def test_case_gets_a_data_key_wrapped_under_the_master_key(db_session: Session) -> None:
    case = create_case(
        db_session, user=_user(db_session), title="Flat 1204", rera_no=None, kek=KEK, kek_id="v1"
    )
    assert len(unwrap_data_key(case.wrapped_dek, kek=KEK, case_id=case.id)) == 32
    assert case.kek_id == "v1"


def test_each_case_has_its_own_data_key(db_session: Session) -> None:
    user = _user(db_session)
    a = create_case(db_session, user=user, title="A", rera_no=None, kek=KEK, kek_id="v1")
    b = create_case(db_session, user=user, title="B", rera_no=None, kek=KEK, kek_id="v1")
    assert unwrap_data_key(a.wrapped_dek, kek=KEK, case_id=a.id) != unwrap_data_key(
        b.wrapped_dek, kek=KEK, case_id=b.id
    )


def test_title_whitespace_is_collapsed(db_session: Session) -> None:
    case = create_case(
        db_session,
        user=_user(db_session),
        title="  Flat   1204 \n Wing B ",
        rera_no=None,
        kek=KEK,
        kek_id="v1",
    )
    assert case.title == "Flat 1204 Wing B"


def test_blank_title_is_rejected(db_session: Session) -> None:
    with pytest.raises(InvalidCase, match="title"):
        create_case(
            db_session, user=_user(db_session), title="   ", rera_no=None, kek=KEK, kek_id="v1"
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, None), ("", None), ("  ", None), (" p5170 0000001 ", "P51700000001")],
)
def test_rera_numbers_are_normalised(raw: str | None, expected: str | None) -> None:
    assert normalize_rera_no(raw) == expected


def test_malformed_rera_number_is_rejected() -> None:
    with pytest.raises(InvalidCase, match="letters and digits"):
        normalize_rera_no("P-517/0001")


def test_cases_are_visible_only_to_their_owner(db_session: Session) -> None:
    owner, stranger = _user(db_session), _user(db_session)
    case = create_case(db_session, user=owner, title="Mine", rera_no=None, kek=KEK, kek_id="v1")
    assert get_owned_case(db_session, case_id=case.id, user=owner) is not None
    assert get_owned_case(db_session, case_id=case.id, user=stranger) is None
    assert [c.id for c in list_cases(db_session, user=owner)] == [case.id]
    assert list_cases(db_session, user=stranger) == []
```

- [ ] **Step 3: Write the failing upload tests**

Create `tests/core/intake/test_upload.py`:

```python
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.accounts.users import get_or_create_user
from packages.core.intake.cases import create_case
from packages.core.intake.models import Case, Document, DocumentAccess
from packages.core.intake.upload import (
    FileTooLarge,
    ScannerUnavailable,
    UploadRejected,
    accept_upload,
    get_case_document,
    list_documents,
    read_document,
)
from packages.core.storage.blobstore import InMemoryBlobStore
from packages.core.storage.crypto import (
    MAGIC,
    DecryptionError,
    document_aad,
    encrypt,
    unwrap_data_key,
)
from packages.core.storage.scanner import ScanError
from tests.fakes import INFECTED, StubScanner

KEK = os.urandom(32)
NOW = datetime(2026, 1, 1, tzinfo=UTC)
PDF = b"%PDF-1.7\nagreement for sale, possession by 31 December 2020\n"
LIMIT = 1024 * 1024


def _setup(session: Session) -> tuple[User, Case]:
    user = get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )
    case = create_case(session, user=user, title="Flat", rera_no=None, kek=KEK, kek_id="v1")
    return user, case


def _upload(
    session: Session,
    user: User,
    case: Case,
    store: InMemoryBlobStore,
    scanner: StubScanner,
    data: bytes = PDF,
    filename: str = "../Agreement.pdf",
    max_bytes: int = LIMIT,
):  # type: ignore[no-untyped-def]
    return accept_upload(
        session,
        case=case,
        user=user,
        filename=filename,
        data=data,
        blobstore=store,
        scanner=scanner,
        kek=KEK,
        max_bytes=max_bytes,
        now=NOW,
    )


def _documents(session: Session, case: Case) -> list[Document]:
    return list(session.scalars(select(Document).where(Document.case_id == case.id)))


def test_upload_stores_only_ciphertext_and_records_the_document(db_session: Session) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    outcome = _upload(db_session, user, case, store, scanner)

    assert outcome.created is True
    document = outcome.document
    assert document.kind == "pdf"
    assert document.media_type == "application/pdf"
    assert document.size_bytes == len(PDF)
    assert document.original_filename == "Agreement.pdf"
    assert document.scanner == "stub"
    assert document.storage_key == f"cases/{case.id}/documents/{document.id}"

    blob = store.blobs[document.storage_key]
    assert blob.startswith(MAGIC)
    assert PDF not in blob
    actions = db_session.scalars(
        select(DocumentAccess.action).where(DocumentAccess.document_id == document.id)
    ).all()
    assert actions == ["upload"]


def test_read_returns_the_original_bytes_and_logs_the_download(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    data = read_document(
        db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
    )
    assert data == PDF
    actions = db_session.scalars(
        select(DocumentAccess.action)
        .where(DocumentAccess.document_id == document.id)
        .order_by(DocumentAccess.id)
    ).all()
    assert actions == ["upload", "download"]


def test_duplicate_upload_is_not_stored_or_scanned_twice(db_session: Session) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    first = _upload(db_session, user, case, store, scanner)
    second = _upload(db_session, user, case, store, scanner, filename="copy.pdf")
    assert second.created is False
    assert second.document.id == first.document.id
    assert scanner.calls == 1
    assert len(store.blobs) == 1


def test_infected_file_is_refused_and_nothing_is_stored(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    with pytest.raises(UploadRejected, match="virus scan"):
        _upload(db_session, user, case, store, StubScanner(result=INFECTED))
    assert store.blobs == {}
    assert _documents(db_session, case) == []


def test_scanner_outage_refuses_the_upload(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    with pytest.raises(ScannerUnavailable):
        _upload(db_session, user, case, store, StubScanner(error=ScanError("down")))
    assert store.blobs == {}
    assert _documents(db_session, case) == []


def test_empty_file_is_refused(db_session: Session) -> None:
    user, case = _setup(db_session)
    with pytest.raises(UploadRejected, match="empty"):
        _upload(db_session, user, case, InMemoryBlobStore(), StubScanner(), data=b"")


def test_oversized_file_is_refused(db_session: Session) -> None:
    user, case = _setup(db_session)
    with pytest.raises(FileTooLarge):
        _upload(db_session, user, case, InMemoryBlobStore(), StubScanner(), max_bytes=10)


def test_unsupported_file_is_refused_before_scanning(db_session: Session) -> None:
    user, case = _setup(db_session)
    scanner = StubScanner()
    with pytest.raises(UploadRejected, match="unsupported"):
        _upload(
            db_session, user, case, InMemoryBlobStore(), scanner, data=b"MZ\x90", filename="a.pdf"
        )
    assert scanner.calls == 0


def test_blob_moved_onto_another_document_fails_to_decrypt(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    first = _upload(db_session, user, case, store, StubScanner()).document
    second = _upload(
        db_session, user, case, store, StubScanner(), data=PDF + b"second"
    ).document
    store.blobs[second.storage_key] = store.blobs[first.storage_key]
    with pytest.raises(DecryptionError):
        read_document(
            db_session, document=second, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )


def test_replaced_content_fails_the_integrity_check(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    dek = unwrap_data_key(case.wrapped_dek, kek=KEK, case_id=case.id)
    store.blobs[document.storage_key] = encrypt(
        b"%PDF-1.7 forged", key=dek, aad=document_aad(document.id)
    )
    with pytest.raises(DecryptionError, match="recorded hash"):
        read_document(
            db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )


def test_another_users_case_is_refused(db_session: Session) -> None:
    _, case = _setup(db_session)
    stranger, _ = _setup(db_session)
    with pytest.raises(PermissionError):
        _upload(db_session, stranger, case, InMemoryBlobStore(), StubScanner())


def test_documents_are_listed_and_fetched_within_their_case(db_session: Session) -> None:
    user, case = _setup(db_session)
    _, other_case = _setup(db_session)
    document = _upload(db_session, user, case, InMemoryBlobStore(), StubScanner()).document
    assert [d.id for d in list_documents(db_session, case=case)] == [document.id]
    assert get_case_document(db_session, case=case, document_id=document.id) is not None
    assert get_case_document(db_session, case=other_case, document_id=document.id) is None
```

- [ ] **Step 4: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/core/intake/test_cases.py tests/core/intake/test_upload.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 5: Write `packages/core/intake/cases.py`**

```python
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case
from packages.core.storage.crypto import generate_data_key, wrap_data_key

MAX_TITLE = 200
_RERA_NO = re.compile(r"[A-Z0-9]{6,32}")


class InvalidCase(ValueError):
    """Case details that cannot be accepted. The message is safe to show."""


def normalize_rera_no(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = re.sub(r"\s+", "", raw).upper()
    if not value:
        return None
    if not _RERA_NO.fullmatch(value):
        raise InvalidCase("a RERA registration number contains only letters and digits")
    return value


def create_case(
    session: Session,
    *,
    user: User,
    title: str,
    rera_no: str | None,
    kek: bytes,
    kek_id: str,
) -> Case:
    clean_title = " ".join(title.split())
    if not clean_title:
        raise InvalidCase("please give the case a title")
    if len(clean_title) > MAX_TITLE:
        raise InvalidCase(f"the title must be at most {MAX_TITLE} characters")
    case_id = uuid.uuid4()
    case = Case(
        id=case_id,
        user_id=user.id,
        title=clean_title,
        rera_no=normalize_rera_no(rera_no),
        wrapped_dek=wrap_data_key(generate_data_key(), kek=kek, case_id=case_id),
        kek_id=kek_id,
    )
    session.add(case)
    session.flush()
    return case


def get_owned_case(session: Session, *, case_id: uuid.UUID, user: User) -> Case | None:
    return session.scalar(select(Case).where(Case.id == case_id, Case.user_id == user.id))


def list_cases(session: Session, *, user: User) -> list[Case]:
    return list(
        session.scalars(
            select(Case).where(Case.user_id == user.id).order_by(Case.created_at.desc(), Case.id)
        )
    )
```

- [ ] **Step 6: Write `packages/core/intake/upload.py`**

```python
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case, Document, DocumentAccess
from packages.core.intake.sniff import UnsupportedFile, detect, sanitize_filename
from packages.core.storage.blobstore import BlobStore
from packages.core.storage.crypto import (
    DecryptionError,
    decrypt,
    document_aad,
    encrypt,
    unwrap_data_key,
)
from packages.core.storage.scanner import ScanError, Scanner

logger = logging.getLogger("rera.intake")


class UploadRejected(ValueError):
    """The file was refused. The message is safe to show the user."""


class FileTooLarge(UploadRejected):
    pass


class ScannerUnavailable(RuntimeError):
    """Scanning could not run, so nothing was stored."""


@dataclass(frozen=True)
class UploadOutcome:
    document: Document
    created: bool


def storage_key(case_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"cases/{case_id}/documents/{document_id}"


def _find_by_hash(session: Session, case: Case, digest: str) -> Document | None:
    return session.scalar(
        select(Document).where(Document.case_id == case.id, Document.sha256 == digest)
    )


def accept_upload(
    session: Session,
    *,
    case: Case,
    user: User,
    filename: str,
    data: bytes,
    blobstore: BlobStore,
    scanner: Scanner,
    kek: bytes,
    max_bytes: int,
    now: datetime,
) -> UploadOutcome:
    """Validate, scan, encrypt, and store one file. Flushes; the caller commits.

    Order matters: nothing reaches storage until the type is recognised and the
    scan is clean. A byte-identical file already in the case is returned as is.
    """
    if case.user_id != user.id:
        raise PermissionError("this case does not belong to the user")
    if not data:
        raise UploadRejected("the file is empty")
    if len(data) > max_bytes:
        raise FileTooLarge(f"the file is larger than {max_bytes // (1024 * 1024)} MB")
    try:
        detected = detect(data, filename)
    except UnsupportedFile as err:
        raise UploadRejected(str(err)) from err

    digest = hashlib.sha256(data).hexdigest()
    existing = _find_by_hash(session, case, digest)
    if existing is not None:
        return UploadOutcome(document=existing, created=False)

    try:
        result = scanner.scan(data)
    except ScanError as err:
        logger.error("virus scan unavailable for case %s: %s", case.id, err)
        raise ScannerUnavailable(
            "virus scanning is temporarily unavailable; please try again shortly"
        ) from err
    if not result.clean:
        logger.warning("infected upload refused for case %s: %s", case.id, result.signature)
        raise UploadRejected("this file failed the virus scan and was not stored")

    document_id = uuid.uuid4()
    key = storage_key(case.id, document_id)
    dek = unwrap_data_key(case.wrapped_dek, kek=kek, case_id=case.id)
    blobstore.put(key, encrypt(data, key=dek, aad=document_aad(document_id)))

    document = Document(
        id=document_id,
        case_id=case.id,
        uploaded_by=user.id,
        original_filename=sanitize_filename(filename),
        kind=detected.kind,
        media_type=detected.media_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        scanner=result.scanner,
        scanned_at=now,
    )
    try:
        with session.begin_nested():
            session.add(document)
            session.flush()
            session.add(
                DocumentAccess(document_id=document_id, user_id=user.id, action="upload", at=now)
            )
    except IntegrityError:
        # The same file was stored by a concurrent request between our check and insert.
        blobstore.delete(key)
        raced = _find_by_hash(session, case, digest)
        if raced is None:
            raise
        return UploadOutcome(document=raced, created=False)
    return UploadOutcome(document=document, created=True)


def read_document(
    session: Session,
    *,
    document: Document,
    case: Case,
    user: User,
    blobstore: BlobStore,
    kek: bytes,
    now: datetime,
) -> bytes:
    """Decrypt a stored document, verify it against its recorded hash, log access."""
    if document.case_id != case.id or case.user_id != user.id:
        raise PermissionError("this document does not belong to the user")
    dek = unwrap_data_key(case.wrapped_dek, kek=kek, case_id=case.id)
    data = decrypt(blobstore.get(document.storage_key), key=dek, aad=document_aad(document.id))
    if hashlib.sha256(data).hexdigest() != document.sha256:
        raise DecryptionError("stored document does not match its recorded hash")
    session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="download", at=now))
    session.flush()
    return data


def get_case_document(
    session: Session, *, case: Case, document_id: uuid.UUID
) -> Document | None:
    return session.scalar(
        select(Document).where(Document.id == document_id, Document.case_id == case.id)
    )


def list_documents(session: Session, *, case: Case) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(Document.case_id == case.id)
            .order_by(Document.uploaded_at, Document.id)
        )
    )
```

- [ ] **Step 7: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/intake -v`
Expected: all pass

- [ ] **Step 8: Prove the scan gate is load-bearing — do not skip**

Temporarily move the `scanner.scan(data)` block below `blobstore.put(...)`.
Run: `.venv/bin/python -m pytest tests/core/intake/test_upload.py -q`
Expected: `test_infected_file_is_refused_and_nothing_is_stored` and
`test_scanner_outage_refuses_the_upload` FAIL (a blob was stored). **Restore the
original order.**

- [ ] **Step 9: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/intake tests/fakes.py tests/core/intake
git commit -m "feat: accept, scan, encrypt, and read case documents"
```

---

### Task 17: Cases and documents API

**Files:**
- Modify: `apps/api/deps.py`, `apps/api/main.py`
- Create: `apps/api/routes/cases.py`
- Test: `tests/api/test_cases.py`

- [ ] **Step 1: Add infrastructure dependencies to `apps/api/deps.py`**

Append (moving imports to the top):

```python
from functools import lru_cache

from packages.core.settings import settings
from packages.core.storage.blobstore import BlobStore, S3BlobStore
from packages.core.storage.scanner import ClamdScanner, Scanner


@lru_cache(maxsize=1)
def _s3_blobstore() -> S3BlobStore:
    return S3BlobStore.from_settings(settings)


def get_blobstore() -> BlobStore:
    return _s3_blobstore()


def get_scanner() -> Scanner:
    return ClamdScanner.from_settings(settings)


def get_kek() -> bytes:
    return settings.master_key()


def get_upload_limit() -> int:
    return settings.max_upload_bytes


BlobStoreDep = Annotated[BlobStore, Depends(get_blobstore)]
ScannerDep = Annotated[Scanner, Depends(get_scanner)]
KekDep = Annotated[bytes, Depends(get_kek)]
UploadLimitDep = Annotated[int, Depends(get_upload_limit)]
```

- [ ] **Step 2: Write `apps/api/routes/cases.py`**

```python
import uuid
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from apps.api.deps import (
    BlobStoreDep,
    CurrentUser,
    KekDep,
    ScannerDep,
    SessionDep,
    UploadLimitDep,
)
from packages.core.accounts.models import User
from packages.core.clock import utcnow
from packages.core.intake.cases import InvalidCase, create_case, get_owned_case, list_cases
from packages.core.intake.models import Case
from packages.core.intake.upload import (
    FileTooLarge,
    ScannerUnavailable,
    UploadRejected,
    accept_upload,
    get_case_document,
    list_documents,
    read_document,
)
from packages.core.settings import settings
from sqlalchemy.orm import Session

router = APIRouter(prefix="/v1/cases", tags=["cases"])


class CaseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rera_no: str | None = Field(default=None, max_length=40)


class CaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    rera_no: str | None
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    kind: str
    media_type: str
    size_bytes: int
    sha256: str
    processing_status: str
    uploaded_at: datetime
    duplicate: bool = False


def _owned_case(session: Session, case_id: uuid.UUID, user: User) -> Case:
    case = get_owned_case(session, case_id=case_id, user=user)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    return case


@router.post("", status_code=201, response_model=CaseOut)
def create(body: CaseCreate, session: SessionDep, user: CurrentUser, kek: KekDep) -> CaseOut:
    try:
        case = create_case(
            session,
            user=user,
            title=body.title,
            rera_no=body.rera_no,
            kek=kek,
            kek_id=settings.master_key_id,
        )
    except InvalidCase as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    session.commit()
    session.refresh(case)
    return CaseOut.model_validate(case)


@router.get("", response_model=list[CaseOut])
def index(session: SessionDep, user: CurrentUser) -> list[CaseOut]:
    return [CaseOut.model_validate(case) for case in list_cases(session, user=user)]


@router.post(
    "/{case_id}/documents",
    status_code=201,
    response_model=DocumentOut,
    responses={200: {"description": "This exact file is already in the case."}},
)
def upload(
    case_id: uuid.UUID,
    file: UploadFile,
    response: Response,
    session: SessionDep,
    user: CurrentUser,
    blobstore: BlobStoreDep,
    scanner: ScannerDep,
    kek: KekDep,
    limit: UploadLimitDep,
) -> DocumentOut:
    case = _owned_case(session, case_id, user)
    data = file.file.read(limit + 1)
    try:
        outcome = accept_upload(
            session,
            case=case,
            user=user,
            filename=file.filename or "upload",
            data=data,
            blobstore=blobstore,
            scanner=scanner,
            kek=kek,
            max_bytes=limit,
            now=utcnow(),
        )
    except FileTooLarge as err:
        raise HTTPException(status_code=413, detail=str(err)) from err
    except UploadRejected as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except ScannerUnavailable as err:
        raise HTTPException(status_code=503, detail=str(err)) from err
    session.commit()
    session.refresh(outcome.document)
    if not outcome.created:
        response.status_code = 200
    return DocumentOut.model_validate(outcome.document).model_copy(
        update={"duplicate": not outcome.created}
    )


@router.get("/{case_id}/documents", response_model=list[DocumentOut])
def documents(case_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> list[DocumentOut]:
    case = _owned_case(session, case_id, user)
    return [DocumentOut.model_validate(d) for d in list_documents(session, case=case)]


@router.get("/{case_id}/documents/{document_id}/content")
def content(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    blobstore: BlobStoreDep,
    kek: KekDep,
) -> Response:
    case = _owned_case(session, case_id, user)
    document = get_case_document(session, case=case, document_id=document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    data = read_document(
        session,
        document=document,
        case=case,
        user=user,
        blobstore=blobstore,
        kek=kek,
        now=utcnow(),
    )
    session.commit()
    return Response(
        content=data,
        media_type=document.media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(document.original_filename)}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
```

(Let `ruff check --fix` sort the `sqlalchemy` import into the third-party group.)

In `apps/api/main.py`, add `from apps.api.routes.cases import router as cases_router`
and `app.include_router(cases_router)`.

- [ ] **Step 3: Write the failing API test**

Create `tests/api/test_cases.py`:

```python
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.deps import get_blobstore, get_kek, get_scanner, get_upload_limit
from apps.api.main import app
from packages.core.accounts.sessions import create_session
from packages.core.accounts.users import get_or_create_user
from packages.core.clock import utcnow
from packages.core.storage.blobstore import InMemoryBlobStore
from packages.core.storage.crypto import MAGIC
from packages.core.storage.scanner import ScanError
from tests.fakes import INFECTED, StubScanner

client = TestClient(app)
PDF = b"%PDF-1.7\nagreement for sale\n"
LIMIT = 1024


@dataclass
class Storage:
    store: InMemoryBlobStore
    scanner: StubScanner


@pytest.fixture
def storage(api_session: Session) -> Iterator[Storage]:
    storage = Storage(store=InMemoryBlobStore(), scanner=StubScanner())
    kek = os.urandom(32)
    app.dependency_overrides[get_blobstore] = lambda: storage.store
    app.dependency_overrides[get_scanner] = lambda: storage.scanner
    app.dependency_overrides[get_kek] = lambda: kek
    app.dependency_overrides[get_upload_limit] = lambda: LIMIT
    yield storage
    for dependency in (get_blobstore, get_scanner, get_kek, get_upload_limit):
        app.dependency_overrides.pop(dependency, None)


def _headers(session: Session) -> dict[str, str]:
    user = get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )
    return {"Authorization": f"Bearer {create_session(session, user=user, now=utcnow())}"}


def _new_case(headers: dict[str, str], title: str = "Flat 1204") -> str:
    response = client.post("/v1/cases", json={"title": title}, headers=headers)
    assert response.status_code == 201
    return str(response.json()["id"])


def _upload(headers: dict[str, str], case_id: str, data: bytes = PDF, name: str = "agreement.pdf"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/v1/cases/{case_id}/documents",
        files={"file": (name, data, "application/pdf")},
        headers=headers,
    )


def test_create_and_list_cases(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = client.post(
        "/v1/cases", json={"title": "Flat 1204", "rera_no": "p5170 0000001"}, headers=headers
    )
    assert response.status_code == 201
    assert response.json()["rera_no"] == "P51700000001"
    listed = client.get("/v1/cases", headers=headers).json()
    assert [c["id"] for c in listed] == [response.json()["id"]]


def test_blank_title_is_422(api_session: Session, storage: Storage) -> None:
    response = client.post("/v1/cases", json={"title": "   "}, headers=_headers(api_session))
    assert response.status_code == 422
    assert "title" in response.json()["detail"]


def test_sign_in_is_required(api_session: Session, storage: Storage) -> None:
    assert client.get("/v1/cases").status_code == 401
    assert client.post("/v1/cases", json={"title": "x"}).status_code == 401


def test_upload_and_download_round_trip(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    response = _upload(headers, case_id, name="../Agreement Final.pdf")
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "pdf"
    assert body["original_filename"] == "Agreement Final.pdf"
    assert body["processing_status"] == "pending"
    assert body["duplicate"] is False

    (blob,) = storage.store.blobs.values()
    assert blob.startswith(MAGIC) and PDF not in blob

    downloaded = client.get(
        f"/v1/cases/{case_id}/documents/{body['id']}/content", headers=headers
    )
    assert downloaded.status_code == 200
    assert downloaded.content == PDF
    assert downloaded.headers["content-type"] == "application/pdf"
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["cache-control"] == "no-store"
    assert "Agreement%20Final.pdf" in downloaded.headers["content-disposition"]


def test_duplicate_upload_returns_200_and_is_flagged(
    api_session: Session, storage: Storage
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    first = _upload(headers, case_id)
    second = _upload(headers, case_id, name="again.pdf")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == first.json()["id"]
    assert len(storage.store.blobs) == 1


def test_infected_upload_is_422_and_not_stored(api_session: Session, storage: Storage) -> None:
    storage.scanner.result = INFECTED
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers))
    assert response.status_code == 422
    assert "virus scan" in response.json()["detail"]
    assert storage.store.blobs == {}


def test_scanner_outage_is_503(api_session: Session, storage: Storage) -> None:
    storage.scanner.error = ScanError("clamd down")
    headers = _headers(api_session)
    assert _upload(headers, _new_case(headers)).status_code == 503
    assert storage.store.blobs == {}


def test_oversized_upload_is_413(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers), data=b"%PDF-1.7" + b"x" * (LIMIT * 2))
    assert response.status_code == 413


def test_unsupported_upload_is_422(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers), data=b"MZ\x90\x00", name="agreement.pdf")
    assert response.status_code == 422
    assert "unsupported" in response.json()["detail"]


def test_documents_are_listed(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    uploaded = _upload(headers, case_id).json()
    listed = client.get(f"/v1/cases/{case_id}/documents", headers=headers).json()
    assert [d["id"] for d in listed] == [uploaded["id"]]


def test_other_peoples_cases_look_like_they_do_not_exist(
    api_session: Session, storage: Storage
) -> None:
    owner, stranger = _headers(api_session), _headers(api_session)
    case_id = _new_case(owner)
    document_id = _upload(owner, case_id).json()["id"]

    assert client.get("/v1/cases", headers=stranger).json() == []
    assert client.get(f"/v1/cases/{case_id}/documents", headers=stranger).status_code == 404
    assert _upload(stranger, case_id).status_code == 404
    content_url = f"/v1/cases/{case_id}/documents/{document_id}/content"
    assert client.get(content_url, headers=stranger).status_code == 404


def test_unknown_case_and_document_are_404(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    assert _upload(headers, str(uuid.uuid4())).status_code == 404
    case_id = _new_case(headers)
    missing = f"/v1/cases/{case_id}/documents/{uuid.uuid4()}/content"
    assert client.get(missing, headers=headers).status_code == 404
```

- [ ] **Step 4: Run it**

Run: `.venv/bin/python -m pytest tests/api/test_cases.py -v`
Expected: all pass (the routes were written in Step 2; if any fail, fix the route, not the test)

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass

- [ ] **Step 6: Commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check --fix . && .venv/bin/mypy packages apps
git add apps/api tests/api/test_cases.py
git commit -m "feat: add case and document endpoints"
```

---

### Task 18: Local stack and an end-to-end smoke check

The unit tests use fakes. This task proves the real SeaweedFS and ClamAV work
with the code. Both healthchecks below were verified while writing this plan:
SeaweedFS only answers inside its container when started with
`-ip.bind=0.0.0.0`, and the ClamAV image ships `clamdcheck.sh`.

**Files:**
- Modify: `infra/docker-compose.yml`
- Create: `scripts/smoke_intake.py`
- Modify: `README.md`

- [ ] **Step 1: Add the services to `infra/docker-compose.yml`**

Add under `services:`:

```yaml
  s3:
    # Local stand-in for Cloudflare R2. Pin a version tag before production use.
    image: chrislusf/seaweedfs:latest
    command: server -s3 -dir=/data -ip.bind=0.0.0.0
    ports: ["8333:8333"]
    volumes: ["s3data:/data"]
    healthcheck:
      test: ["CMD-SHELL", "wget -q -O /dev/null http://localhost:8333/healthz || exit 1"]
      interval: 5s
      retries: 20

  clamav:
    # The :stable tag has no ARM64 build; :stable-debian does. Uses ~1 GB RAM.
    image: clamav/clamav:stable-debian
    ports: ["3310:3310"]
    volumes: ["clamdb:/var/lib/clamav"]
    healthcheck:
      test: ["CMD", "clamdcheck.sh"]
      interval: 15s
      retries: 20
      start_period: 300s
```

In the `api` service, add to `environment`:

```yaml
      S3_ENDPOINT_URL: http://s3:8333
      CLAMD_HOST: clamav
```

and to `depends_on`:

```yaml
      s3: {condition: service_healthy}
      clamav: {condition: service_healthy}
```

and under the top-level `volumes:` add `s3data:` and `clamdb:`.

- [ ] **Step 2: Create `scripts/smoke_intake.py`**

```python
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
    print(f"clamd: clean file passed={clean.clean}, EICAR caught={not infected.clean} "
          f"({infected.signature})")

    store = S3BlobStore.from_settings(settings)
    store.ensure_bucket()
    dek, document_id = generate_data_key(), uuid.uuid4()
    key = f"smoke/{document_id}"
    store.put(key, encrypt(b"smoke", key=dek, aad=document_aad(document_id)))
    round_trip = decrypt(store.get(key), key=dek, aad=document_aad(document_id)) == b"smoke"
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
```

- [ ] **Step 3: Bring the stack up and run the smoke check**

Run: `docker compose -f infra/docker-compose.yml up -d db redis s3 clamav`
Then wait until all four are healthy (ClamAV downloads signatures on first start,
which can take several minutes):
`docker compose -f infra/docker-compose.yml ps`
Then: `.venv/bin/python scripts/smoke_intake.py`
Expected:

```
clamd: clean file passed=True, EICAR caught=True (Eicar-Test-Signature)
s3: encrypted round trip=True, delete=True
```

and exit code 0.

- [ ] **Step 4: Walk through the API by hand**

Run the API: `.venv/bin/uvicorn apps.api.main:app --port 8000`
In another shell:

```bash
curl -s -X POST localhost:8000/v1/auth/otp/request \
  -H 'content-type: application/json' \
  -d '{"channel":"email","identifier":"you@example.com"}'
```

Read the code from the API log line `DEV OTP for you@example.com via email: NNNNNN`,
then verify with the returned `challenge_id`, create a case with the token, and
upload a real PDF:

```bash
curl -s -X POST localhost:8000/v1/cases/$CASE_ID/documents \
  -H "Authorization: Bearer $TOKEN" -F "file=@/path/to/agreement.pdf"
```

Expected: `201` with `"kind":"pdf"`. Uploading the same file again returns `200`
with `"duplicate":true`.

- [ ] **Step 5: Document local development**

Append to `README.md`:

````markdown
## Local development

Requires Docker (Colima or Docker Desktop) and Python 3.12.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
docker compose -f infra/docker-compose.yml up -d db redis s3 clamav
.venv/bin/alembic upgrade head
.venv/bin/python -m packages.core.corpus.cli corpus-data
.venv/bin/python -m packages.core.relief.cli import-mclr reference-data/mclr/sbi_highest_mclr.csv
.venv/bin/python scripts/smoke_intake.py
.venv/bin/uvicorn apps.api.main:app --reload
```

The MCLR CSV is curated by hand from SBI's published rates — see
`reference-data/mclr/README.md`. Until it exists, triage returns 503.

In development, one-time codes are written to the API log, not sent.
````

- [ ] **Step 6: Commit**

```bash
git add infra/docker-compose.yml scripts/smoke_intake.py README.md
git commit -m "chore: run SeaweedFS and ClamAV locally, add an intake smoke check"
```

---

## Definition of Done for Plan 2A

- [ ] `python -m packages.core.corpus.cli corpus-data` loads the corpus
- [ ] `python -m packages.core.relief.cli import-mclr` imports a curated CSV,
      is idempotent, and refuses silent corrections
- [ ] Triage reads MCLR history from the database and returns 503 when none is loaded
- [ ] Domain error text is logged, never returned to the public
- [ ] Sign-in by one-time code works for Indian mobiles and email; codes are
      hashed, expire, are attempt-limited, and requests are rate-limited
- [ ] Sessions are opaque bearer tokens stored only as hashes, and can be revoked
- [ ] Production refuses to start with development secrets or the console OTP sender
- [ ] Every stored document is AES-256-GCM encrypted under its case's data key,
      bound to its document id, and checked against its SHA-256 on read
- [ ] Files are typed by content, virus-scanned before storage, deduplicated per
      case, and refused cleanly when unsupported, oversized, infected, or when
      scanning is down
- [ ] Other users' cases and documents return 404
- [ ] Every upload and download is recorded in `document_access_log`
- [ ] `alembic check` is clean at `0004`, and CI is green
- [ ] `scripts/smoke_intake.py` passes against the local SeaweedFS and ClamAV

## Handoff to Plan 2B

### What the reviews changed during execution

Plan 2A was executed task by task with spec and quality reviews. These changes go
beyond the task text above and are now part of the codebase:

- **Settings guard** compares decoded key bytes, rejects constant keys and short
  OTP secrets, requires a real object-store endpoint in production, refuses the
  development master key with any non-local store in every environment, and
  reports configuration errors without echoing submitted values.
- **MCLR import** rejects rates with more than 4 decimal places, requires
  `--allow-correction` for source-only changes, accepts Excel UTF-8 BOMs, and
  prints each correction and the covered date range.
- **OTP** issuance and verification are serialised per destination with a
  Postgres advisory lock; a 10-per-day cap and a 24-hour lockout after 15 failed
  attempts bound guessing to ≈0.55% per account per year.
- **Encryption format frozen:** the `RAE1` header is authenticated; document blobs
  are bound to case and document ids via `encrypt_document`/`decrypt_document`; a
  known-answer test guards the format.
- **Scanner** has a total deadline, a reply-size cap, exact-match on `stream: OK`,
  and `ScanTooLarge` for clamd's stream limit.
- **Type detection** allows only a BOM/whitespace before `%PDF-` (polyglots are
  refused), keeps Indic zero-width joiners in filenames, and recognises more HEIF
  brands; downloads carry the detected type's extension.
- **Upload path** never orphans a blob (any failure after `put` deletes it, and a
  failed commit deletes a newly stored blob), logs integrity failures at CRITICAL,
  takes a non-blocking upload slot first, and an ASGI middleware rejects
  unauthenticated or oversized upload bodies before the multipart parser buffers
  them. The DB pool is sized for upload concurrency.
- **Local stack** binds every port to loopback, fronts the API with Caddy
  (26 MB body limit), mounts `/tmp` as a 512 MB tmpfs, and sets ClamAV's
  `StreamMaxLength` to 30 MB.

### Must be done before real users or documents

- **SMS:** DLT registration and an MSG91 `OtpSender`; per-IP and global limits on
  `/v1/auth/otp/request`, Cloudflare bot protection, and an SMS spend alarm.
- **Account takeover via recycled numbers:** record `last_login_at`; require a
  second factor (linked email) before showing documents on SMS-only accounts
  dormant ≥90 days; add `revoke_all_sessions(user)`.
- **Lockout abuse:** monitoring and a support unlock; consider escalating lockouts.
- **Per-user limits:** upload/download rate limits, a storage quota, and a download
  concurrency cap. Per-IP limits so bogus bearer tokens cannot make the parser
  buffer bodies.
- **Master key:** offline backup (password manager + an offline copy), a tested
  recovery drill, a key registry keyed by `kek_id` plus a re-wrap job before the
  first rotation.
- **Backups:** bucket versioning or object lock; back up Postgres at least as often
  as the bucket (wrapped keys live only in Postgres).
- **DPDP:** consent notice and record; retention and cleanup for `otp_challenges`
  and `auth_sessions`; erasure must delete object-store blobs (DB cascades do not);
  decide whether audit rows survive erasure as tombstones; encrypted swap or no
  swap on the host (uploads are spooled to `/tmp`).
- **Environments:** any non-local environment must set `ENVIRONMENT` explicitly; a
  production compose file that supplies secrets instead of dev defaults; run
  `alembic upgrade head` on container start; Caddy with the real domain and TLS;
  pin image versions.
- **MCLR history freshness:** triage must not silently use a stale latest rate.
- **Frontend token storage:** decide between in-memory + refresh, or HttpOnly
  SameSite cookies with CSRF protection; avoid `localStorage` without a strict CSP.

### Later

- A `DomainError` base type so programming-bug `ValueError`s surface as 500s.
- Cache the MCLR rate list; move scanning and storage off the request thread.
- Orphan-blob reconciliation job; periodic rescans when signatures update; a
  policy for encrypted PDFs/archives (`Heuristics.Encrypted.*`).
- A `reupload` audit action; `CSP: sandbox` and `CORP` headers on downloads; an
  ASCII `filename=` fallback; a length CHECK on `cases.wrapped_dek`.
- Email detection by `Subject:` alone; a clearer "re-export as UTF-8" error.


Plan 2B (document processing) picks up every `documents` row with
`processing_status = 'pending'` and adds:

- an ARQ worker with idempotent jobs keyed on `(document_id, stage, input_hash)`
- text extraction with **pypdfium2** and a text-layer quality check
- OCR fallback behind an `OcrEngine` interface, **Tesseract** first
  (`eng+hin+mar`), PaddleOCR only if it measurably reads real scans better
- `doc_pages` and `doc_chunks`
- WhatsApp export and `.eml` parsers; `.eml` attachments become child documents
- photo EXIF extraction
- failure handling: a document that cannot be processed becomes an evidence gap,
  not a crashed pipeline

Carried forward from this plan:

- The DLT registration and an MSG91 `OtpSender` are needed before production.
- A blob can still be orphaned if the process crashes between `blobstore.put`
  and the commit, or if the cleanup delete itself fails (it is logged). Add a
  reconciliation job that deletes storage keys with no `documents` row.
- The DPDP consent notice and its record are not built yet. They must exist
  before the first real upload.
- Budget ~1 GB RAM for ClamAV on the production host.
