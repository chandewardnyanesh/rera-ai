# RERA AI — Plan 1: Foundations & Legal Corpus Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the running stack and build the deterministic legal core — a
citation resolver that fails closed, and an interest/delay engine accurate to the
rupee.

**Architecture:** Single-host Docker Compose (Postgres 16 + pgvector, Redis,
FastAPI). All legal logic lives in `packages/core` as pure, importable functions
with no HTTP or database coupling at the computation layer. The corpus is
hand-curated YAML under `corpus-data/`, loaded into `corpus_nodes` with stable
hierarchical IDs. Interest is a time-series computation over MCLR rate periods,
per payment tranche.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2,
pytest, Docker Compose, Postgres 16 + pgvector, Redis, ruff, mypy.

---

## Day Map

| Day | Tasks | Deliverable |
|---|---|---|
| 1 | 1–2 | Compose stack up, `/health` green, CI passing |
| 2 | 3–4 | Alembic wired, `corpus_nodes` migrated |
| 3 | 5 | Corpus YAML format + loader |
| 4 | 6 | Citation resolver, fails closed |
| 5 | 7 | MCLR table + migration |
| 6 | 8 | Rate-period splitting |
| 7 | 9 | Per-tranche interest calculator |
| 8 | 10 | Delay computation |
| 9 | 11 | Golden-case fixture harness |
| 10 | 12 | Stage 0 triage service + buffer |

---

## File Structure

**Created in this plan:**

| Path | Responsibility |
|---|---|
| `pyproject.toml` | Deps, ruff/mypy/pytest config |
| `infra/docker-compose.yml` | Postgres+pgvector, Redis, api |
| `infra/Dockerfile.api` | API image |
| `apps/api/main.py` | FastAPI app, health only. **No legal logic** |
| `packages/core/db.py` | Engine, session factory, Base |
| `packages/core/settings.py` | Pydantic settings from env |
| `packages/core/corpus/models.py` | `CorpusNode` ORM model |
| `packages/core/corpus/schema.py` | Pydantic schemas for corpus YAML |
| `packages/core/corpus/loader.py` | YAML → one row per provision version |
| `packages/core/corpus/validation.py` | Corpus invariants: no overlapping versions, parents exist |
| `packages/core/corpus/store.py` | Replace the stored corpus in one transaction |
| `packages/core/corpus/resolver.py` | Version-aware citation resolution, fails closed |
| `packages/core/relief/models.py` | `MclrRate` ORM model |
| `packages/core/relief/rate_periods.py` | Split a span into rate periods |
| `packages/core/relief/interest.py` | Per-tranche interest computation |
| `packages/core/relief/delay.py` | Possession delay computation |
| `packages/core/triage.py` | Stage 0 free triage |
| `alembic/` | Migrations |
| `tests/` | Mirrors package structure |
| `tests/fixtures/cases/` | Golden cases |
| `.github/workflows/ci.yml` | ruff, mypy, pytest |

---

### Task 1: Project scaffolding and Compose stack

**Files:**
- Create: `pyproject.toml`
- Create: `packages/core/__init__.py`, `packages/core/settings.py`
- Create: `apps/api/__init__.py`, `apps/api/main.py`
- Create: `infra/docker-compose.yml`, `infra/Dockerfile.api`
- Create: `.env.example`
- Test: `tests/api/test_health.py`

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "rera-ai"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.32",
    "sqlalchemy>=2.0.36",
    "alembic>=1.14",
    "psycopg[binary]>=3.2",
    "pydantic>=2.10",
    "pydantic-settings>=2.7",
    "pyyaml>=6.0",
]

[project.optional-dependencies]
dev = ["pytest>=8.3", "pytest-cov>=6.0", "httpx>=0.28", "ruff>=0.8", "mypy>=1.14", "types-PyYAML"]

[tool.setuptools.packages.find]
where = ["."]
include = ["packages*", "apps*"]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM"]

[tool.mypy]
python_version = "3.12"
strict = true
ignore_missing_imports = true

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
```

- [ ] **Step 2: Create `packages/core/settings.py`**

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rera:rera@localhost:5432/rera"
    redis_url: str = "redis://localhost:6379/0"
    environment: str = "development"

    # Prescribed interest = SBI highest MCLR + this spread.
    # Config, NOT a constant — verify against current Maharashtra rules.
    interest_spread_over_mclr: str = "0.02"


settings = Settings()
```

- [ ] **Step 3: Write the failing test**

Create `tests/api/test_health.py`:

```python
from fastapi.testclient import TestClient

from apps.api.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 4: Run the test to verify it fails**

Run: `python -m pytest tests/api/test_health.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.api.main'`

- [ ] **Step 5: Write the minimal implementation**

Create `apps/api/main.py`:

```python
from fastapi import FastAPI

app = FastAPI(title="RERA AI API")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

Create empty `apps/__init__.py`, `apps/api/__init__.py`, `packages/__init__.py`,
`packages/core/__init__.py`, `tests/__init__.py`, `tests/api/__init__.py`.

- [ ] **Step 6: Run the test to verify it passes**

Run: `python -m pytest tests/api/test_health.py -v`
Expected: PASS

- [ ] **Step 7: Create `infra/docker-compose.yml`**

```yaml
services:
  db:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: rera
      POSTGRES_PASSWORD: rera
      POSTGRES_DB: rera
    ports: ["5432:5432"]
    volumes: ["pgdata:/var/lib/postgresql/data"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U rera"]
      interval: 5s
      retries: 10

  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      retries: 10

  api:
    build:
      context: ..
      dockerfile: infra/Dockerfile.api
    environment:
      DATABASE_URL: postgresql+psycopg://rera:rera@db:5432/rera
      REDIS_URL: redis://redis:6379/0
    ports: ["8000:8000"]
    depends_on:
      db: {condition: service_healthy}
      redis: {condition: service_healthy}

volumes:
  pgdata:
```

- [ ] **Step 8: Create `infra/Dockerfile.api`**

```dockerfile
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e . 2>/dev/null || pip install --no-cache-dir \
    fastapi uvicorn[standard] sqlalchemy alembic "psycopg[binary]" \
    pydantic pydantic-settings pyyaml

COPY packages ./packages
COPY apps ./apps
COPY alembic.ini ./
COPY alembic ./alembic

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 9: Create `.env.example`**

```
DATABASE_URL=postgresql+psycopg://rera:rera@localhost:5432/rera
REDIS_URL=redis://localhost:6379/0
ENVIRONMENT=development
INTEREST_SPREAD_OVER_MCLR=0.02
```

- [ ] **Step 10: Verify the stack starts**

Run: `docker compose -f infra/docker-compose.yml up -d db redis`
Then: `docker compose -f infra/docker-compose.yml ps`
Expected: both `db` and `redis` show `healthy`

- [ ] **Step 11: Commit**

```bash
git add pyproject.toml packages apps infra .env.example tests
git commit -m "feat: scaffold project, Compose stack, and health endpoint"
```

---

### Task 2: CI workflow

**Files:**
- Create: `.github/workflows/ci.yml`

- [ ] **Step 1: Create the workflow**

```yaml
name: CI

on:
  push: {branches: [main]}
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: pgvector/pgvector:pg16
        env:
          POSTGRES_USER: rera
          POSTGRES_PASSWORD: rera
          POSTGRES_DB: rera
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U rera"
          --health-interval 5s --health-retries 10
    env:
      DATABASE_URL: postgresql+psycopg://rera:rera@localhost:5432/rera
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e ".[dev]"
      - run: ruff check .
      - run: ruff format --check .
      - run: mypy packages apps
      - run: pytest --cov=packages --cov-report=term-missing
```

- [ ] **Step 2: Verify locally before pushing**

Run: `ruff check . && ruff format --check . && mypy packages apps && pytest`
Expected: all four pass

- [ ] **Step 3: Commit and push**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: add lint, type-check, and test workflow"
git push
```

- [ ] **Step 4: Confirm CI is green**

Run: `gh run watch`
Expected: workflow concludes with `success`

---

### Task 3: Database session plumbing

**Files:**
- Create: `packages/core/db.py`
- Test: `tests/core/test_db.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/test_db.py`:

```python
from sqlalchemy import text

from packages.core.db import Base, session_scope


def test_base_has_metadata() -> None:
    assert Base.metadata is not None


def test_session_scope_executes_query() -> None:
    with session_scope() as session:
        result = session.execute(text("SELECT 1")).scalar_one()
    assert result == 1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/core/test_db.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.db'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/db.py`:

```python
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from packages.core.settings import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
```

Create empty `tests/core/__init__.py`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/core/test_db.py -v`
Expected: PASS (requires the `db` service running)

- [ ] **Step 5: Commit**

```bash
git add packages/core/db.py tests/core
git commit -m "feat: add database engine and session scope"
```

---

### Task 4: Alembic and the corpus_nodes migration

**Files:**
- Create: `alembic.ini`, `alembic/env.py`, `alembic/versions/0001_corpus_nodes.py`
- Create: `packages/core/corpus/__init__.py`, `packages/core/corpus/models.py`
- Test: `tests/core/corpus/test_models.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/corpus/test_models.py`:

```python
from datetime import date

from packages.core.corpus.models import CorpusNode
from packages.core.db import session_scope


def test_corpus_node_roundtrip() -> None:
    node = CorpusNode(
        id="TEST_ACT/s1",
        instrument="act",
        citation_label="Section 1, Test Act",
        text="This is section one.",
        text_hash="abc123",
        effective_from=date(2016, 5, 1),
        effective_to=None,
        parent_id=None,
    )
    with session_scope() as session:
        session.merge(node)

    with session_scope() as session:
        loaded = session.get(CorpusNode, "TEST_ACT/s1")
        assert loaded is not None
        assert loaded.citation_label == "Section 1, Test Act"
        session.delete(loaded)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/core/corpus/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.corpus'`

- [ ] **Step 3: Write the model**

Create `packages/core/corpus/models.py`:

```python
from datetime import date

from sqlalchemy import Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base


class CorpusNode(Base):
    __tablename__ = "corpus_nodes"

    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    instrument: Mapped[str] = mapped_column(String(32))
    citation_label: Mapped[str] = mapped_column(String(512))
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("corpus_nodes.id"), nullable=True
    )
```

Create empty `packages/core/corpus/__init__.py` and `tests/core/corpus/__init__.py`.

- [ ] **Step 4: Create `alembic.ini`**

```ini
[alembic]
script_location = alembic
prepend_sys_path = .

[loggers]
keys = root

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[handler_console]
class = StreamHandler
args = (sys.stderr,)
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
```

- [ ] **Step 5: Create `alembic/env.py`**

```python
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from packages.core.corpus import models as corpus_models  # noqa: F401
from packages.core.db import Base
from packages.core.settings import settings

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

Create `alembic/script.py.mako` with the standard Alembic template (run
`alembic init alembic` in a scratch directory and copy it, then overwrite `env.py`
with the above).

- [ ] **Step 6: Generate and apply the migration**

Run: `alembic revision --autogenerate -m "corpus_nodes"`
Then: `alembic upgrade head`
Expected: `corpus_nodes` table created

- [ ] **Step 7: Run the test to verify it passes**

Run: `python -m pytest tests/core/corpus/test_models.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add alembic.ini alembic packages/core/corpus tests/core/corpus
git commit -m "feat: add Alembic and corpus_nodes table"
```

---

### Task 5: Corpus YAML format, loader, validation, and store

> **Revised after Task 4 review.** `corpus_nodes` rows are *versions* of a provision,
> keyed on `(id, effective_from)`. The loader must therefore emit one row per
> version, validate that versions of one provision never overlap, and support
> amendments. The DB's deferred `ex_corpus_nodes_no_overlapping_versions`
> constraint is the backstop; the loader rejects bad corpus data *before* it
> reaches the database, with a readable error.

The corpus is hand-curated YAML, one file per instrument, version-controlled and
reviewable. A node carries either a single `text` (in force for the file's
window) or an explicit `versions` list (for amended provisions).

**Files:**
- Create: `corpus-data/rera_act_2016.yaml`
- Create: `packages/core/corpus/schema.py` — YAML shape (Pydantic)
- Create: `packages/core/corpus/loader.py` — YAML → `CorpusNode` rows
- Create: `packages/core/corpus/validation.py` — corpus invariants
- Create: `packages/core/corpus/store.py` — replace the stored corpus
- Test: `tests/core/corpus/test_loader.py`, `tests/core/corpus/test_validation.py`, `tests/core/corpus/test_store.py`

- [ ] **Step 1: Create the corpus source file**

Create `corpus-data/rera_act_2016.yaml`. Text is abridged for the fixture —
**replace with verbatim statutory text, and have the retained advocate confirm
commencement dates, before launch**:

```yaml
# RERA Act, 2016 — sections commenced on different dates. Sections 3-19
# (registration, promoter obligations, allottee rights) are understood to have
# commenced on 2017-05-01. VERIFY commencement dates with counsel before launch.
instrument: act
id_prefix: RERA_ACT_2016
citation_suffix: "RERA Act, 2016"
effective_from: 2017-05-01
nodes:
  - id: s18
    label: "Section 18"
    text: "Return of amount and compensation."
    children:
      - id: "1"
        label: "Section 18(1)"
        text: >-
          If the promoter fails to complete or is unable to give possession of an
          apartment, plot or building in accordance with the terms of the
          agreement for sale or, as the case may be, duly completed by the date
          specified therein, he shall be liable on demand to the allottees, in
          case the allottee wishes to withdraw from the project, without
          prejudice to any other remedy available, to return the amount received
          by him in respect of that apartment, plot, building, with interest at
          such rate as may be prescribed in this behalf including compensation
          in the manner as provided under this Act.
        children:
          - id: proviso
            label: "Proviso to Section 18(1)"
            text: >-
              Provided that where an allottee does not intend to withdraw from
              the project, he shall be paid, by the promoter, interest for every
              month of delay, till the handing over of the possession, at such
              rate as may be prescribed.
```

- [ ] **Step 2: Write the failing loader tests**

Create `tests/core/corpus/test_loader.py`:

```python
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from packages.core.corpus.loader import load_corpus_file, text_hash

FIXTURE = Path("corpus-data/rera_act_2016.yaml")


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "instrument.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_loader_produces_stable_hierarchical_ids() -> None:
    ids = {n.id for n in load_corpus_file(FIXTURE)}
    assert ids == {
        "RERA_ACT_2016/s18",
        "RERA_ACT_2016/s18/1",
        "RERA_ACT_2016/s18/1/proviso",
    }


def test_loader_sets_parent_links() -> None:
    nodes = {n.id: n for n in load_corpus_file(FIXTURE)}
    assert nodes["RERA_ACT_2016/s18"].parent_id is None
    assert nodes["RERA_ACT_2016/s18/1"].parent_id == "RERA_ACT_2016/s18"
    assert nodes["RERA_ACT_2016/s18/1/proviso"].parent_id == "RERA_ACT_2016/s18/1"


def test_loader_builds_citation_labels() -> None:
    nodes = {n.id: n for n in load_corpus_file(FIXTURE)}
    assert nodes["RERA_ACT_2016/s18/1"].citation_label == "Section 18(1), RERA Act, 2016"


def test_single_text_node_takes_the_file_window() -> None:
    nodes = {n.id: n for n in load_corpus_file(FIXTURE)}
    assert nodes["RERA_ACT_2016/s18/1"].effective_from == date(2017, 5, 1)
    assert nodes["RERA_ACT_2016/s18/1"].effective_to is None


def test_text_hash_is_sha256_of_stored_text() -> None:
    for node in load_corpus_file(FIXTURE):
        assert node.text_hash == text_hash(node.text)
        assert len(node.text_hash) == 64


def test_versioned_node_emits_one_row_per_version(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: rules
id_prefix: MH_RULES_2017
citation_suffix: "Maharashtra RERA Rules, 2017"
effective_from: 2017-05-01
nodes:
  - id: r18
    label: "Rule 18"
    versions:
      - effective_from: 2017-05-01
        effective_to: 2019-06-01
        text: "Original wording."
      - effective_from: 2019-06-01
        text: "Amended wording."
""",
    )
    rows = sorted(load_corpus_file(path), key=lambda n: n.effective_from)
    assert [(r.id, r.effective_from, r.effective_to, r.text) for r in rows] == [
        ("MH_RULES_2017/r18", date(2017, 5, 1), date(2019, 6, 1), "Original wording."),
        ("MH_RULES_2017/r18", date(2019, 6, 1), None, "Amended wording."),
    ]


def test_node_with_both_text_and_versions_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording."
    versions:
      - effective_from: 2017-05-01
        text: "Other wording."
""",
    )
    with pytest.raises(ValidationError, match="exactly one of 'text' or 'versions'"):
        load_corpus_file(path)


def test_unknown_instrument_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: blogpost
id_prefix: X
citation_suffix: "X"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording."
""",
    )
    with pytest.raises(ValidationError, match="unknown instrument"):
        load_corpus_file(path)


def test_node_id_containing_a_slash_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - id: "s1/2"
    label: "Section 1"
    text: "Wording."
""",
    )
    with pytest.raises(ValidationError, match="must not contain '/'"):
        load_corpus_file(path)
```

- [ ] **Step 3: Write the failing validation tests**

Create `tests/core/corpus/test_validation.py`:

```python
from datetime import date

import pytest

from packages.core.corpus.loader import text_hash
from packages.core.corpus.models import CorpusNode
from packages.core.corpus.validation import CorpusValidationError, validate_corpus


def _node(
    node_id: str,
    frm: date,
    to: date | None = None,
    parent_id: str | None = None,
) -> CorpusNode:
    return CorpusNode(
        id=node_id,
        effective_from=frm,
        effective_to=to,
        instrument="rules",
        citation_label=f"Label {node_id}",
        text="t",
        text_hash=text_hash("t"),
        parent_id=parent_id,
    )


def test_adjacent_versions_are_valid() -> None:
    validate_corpus(
        [
            _node("R/1", date(2017, 5, 1), date(2019, 6, 1)),
            _node("R/1", date(2019, 6, 1)),
        ]
    )


def test_overlapping_versions_are_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="R/1: version from 2017-05-01 overlaps"):
        validate_corpus([_node("R/1", date(2017, 5, 1)), _node("R/1", date(2019, 6, 1))])


def test_duplicate_version_start_is_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="duplicate version"):
        validate_corpus([_node("R/1", date(2017, 5, 1)), _node("R/1", date(2017, 5, 1))])


def test_inverted_window_is_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="empty or inverted window"):
        validate_corpus([_node("R/1", date(2019, 1, 1), date(2017, 1, 1))])


def test_unknown_parent_is_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="parent R/9 not in corpus"):
        validate_corpus([_node("R/1/a", date(2017, 5, 1), parent_id="R/9")])


def test_every_problem_is_reported_at_once() -> None:
    with pytest.raises(CorpusValidationError) as exc:
        validate_corpus(
            [
                _node("R/1", date(2019, 1, 1), date(2017, 1, 1)),
                _node("R/2/a", date(2017, 5, 1), parent_id="R/9"),
            ]
        )
    assert "R/1" in str(exc.value)
    assert "R/2/a" in str(exc.value)
```

- [ ] **Step 4: Run both test files to verify they fail**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_loader.py tests/core/corpus/test_validation.py -v`
Expected: FAIL — `ModuleNotFoundError` for `packages.core.corpus.loader` / `validation`

- [ ] **Step 5: Write the schema**

Create `packages/core/corpus/schema.py`:

```python
from datetime import date

from pydantic import BaseModel, field_validator, model_validator

from packages.core.corpus.models import INSTRUMENTS


class RawVersion(BaseModel):
    effective_from: date
    effective_to: date | None = None
    text: str


class RawNode(BaseModel):
    id: str
    label: str
    text: str | None = None
    versions: list[RawVersion] = []
    children: list["RawNode"] = []

    @field_validator("id")
    @classmethod
    def _id_is_one_path_segment(cls, value: str) -> str:
        if not value or "/" in value:
            raise ValueError(f"node id {value!r} must be non-empty and must not contain '/'")
        return value

    @model_validator(mode="after")
    def _text_xor_versions(self) -> "RawNode":
        if (self.text is None) == (not self.versions):
            raise ValueError(f"node {self.id!r}: give exactly one of 'text' or 'versions'")
        return self


class CorpusFile(BaseModel):
    instrument: str
    id_prefix: str
    citation_suffix: str
    effective_from: date
    effective_to: date | None = None
    nodes: list[RawNode]

    @field_validator("instrument")
    @classmethod
    def _known_instrument(cls, value: str) -> str:
        if value not in INSTRUMENTS:
            raise ValueError(f"unknown instrument {value!r}; expected one of {INSTRUMENTS}")
        return value
```

- [ ] **Step 6: Write the validation module**

Create `packages/core/corpus/validation.py`:

```python
from collections import defaultdict
from collections.abc import Sequence
from itertools import pairwise

from packages.core.corpus.models import CorpusNode


class CorpusValidationError(ValueError):
    """The corpus is internally inconsistent. Never load a partial corpus."""


def validate_corpus(nodes: Sequence[CorpusNode]) -> None:
    """Check every invariant and report all violations together."""
    problems: list[str] = []
    versions_by_id: dict[str, list[CorpusNode]] = defaultdict(list)
    for node in nodes:
        versions_by_id[node.id].append(node)
        if node.effective_to is not None and node.effective_to <= node.effective_from:
            problems.append(
                f"{node.id}: empty or inverted window "
                f"[{node.effective_from}, {node.effective_to})"
            )

    for node_id, versions in versions_by_id.items():
        ordered = sorted(versions, key=lambda v: v.effective_from)
        for earlier, later in pairwise(ordered):
            if earlier.effective_from == later.effective_from:
                problems.append(f"{node_id}: duplicate version from {later.effective_from}")
            elif earlier.effective_to is None or earlier.effective_to > later.effective_from:
                problems.append(
                    f"{node_id}: version from {earlier.effective_from} overlaps "
                    f"version from {later.effective_from}"
                )

    for node in nodes:
        if node.parent_id is not None and node.parent_id not in versions_by_id:
            problems.append(f"{node.id}: parent {node.parent_id} not in corpus")

    if problems:
        raise CorpusValidationError("; ".join(sorted(set(problems))))
```

- [ ] **Step 7: Write the loader**

Create `packages/core/corpus/loader.py`:

```python
import hashlib
from pathlib import Path

import yaml

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.schema import CorpusFile, RawNode, RawVersion
from packages.core.corpus.validation import validate_corpus


def text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _versions(raw: RawNode, spec: CorpusFile) -> list[RawVersion]:
    if raw.versions:
        return raw.versions
    if raw.text is None:  # unreachable: RawNode enforces text xor versions
        raise ValueError(f"node {raw.id!r} has neither text nor versions")
    return [
        RawVersion(
            effective_from=spec.effective_from,
            effective_to=spec.effective_to,
            text=raw.text,
        )
    ]


def _flatten(
    raw: RawNode,
    parent_id: str | None,
    prefix: str,
    spec: CorpusFile,
    out: list[CorpusNode],
) -> None:
    node_id = f"{prefix}/{raw.id}"
    for version in _versions(raw, spec):
        out.append(
            CorpusNode(
                id=node_id,
                effective_from=version.effective_from,
                effective_to=version.effective_to,
                instrument=spec.instrument,
                citation_label=f"{raw.label}, {spec.citation_suffix}",
                text=version.text.strip(),
                text_hash=text_hash(version.text),
                parent_id=parent_id,
            )
        )
    for child in raw.children:
        _flatten(child, node_id, node_id, spec, out)


def load_corpus_file(path: Path) -> list[CorpusNode]:
    spec = CorpusFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    out: list[CorpusNode] = []
    for raw in spec.nodes:
        _flatten(raw, None, spec.id_prefix, spec, out)
    validate_corpus(out)
    return out


def load_corpus_dir(directory: Path) -> list[CorpusNode]:
    nodes: list[CorpusNode] = []
    for path in sorted(directory.glob("*.yaml")):
        nodes.extend(load_corpus_file(path))
    validate_corpus(nodes)
    return nodes
```

- [ ] **Step 8: Run the loader and validation tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_loader.py tests/core/corpus/test_validation.py -v`
Expected: 15 passed

- [ ] **Step 9: Write the failing store test**

`replace_corpus` swaps the whole stored corpus inside the caller's transaction.
The test rolls back so the shared database is never modified.

Create `tests/core/corpus/test_store.py`:

```python
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from packages.core.corpus.loader import load_corpus_file, text_hash
from packages.core.corpus.models import CorpusNode
from packages.core.corpus.store import replace_corpus
from packages.core.corpus.validation import CorpusValidationError
from packages.core.db import SessionFactory

FIXTURE = Path("corpus-data/rera_act_2016.yaml")


def test_replace_corpus_stores_every_version() -> None:
    session = SessionFactory()
    try:
        written = replace_corpus(session, load_corpus_file(FIXTURE))
        stored = session.scalar(select(func.count()).select_from(CorpusNode))
        assert written == 3
        assert stored == 3
    finally:
        session.rollback()
        session.close()


def test_replace_corpus_refuses_invalid_corpus_before_touching_the_db() -> None:
    bad = [
        CorpusNode(
            id="R/1",
            effective_from=date(2017, 5, 1),
            effective_to=None,
            instrument="rules",
            citation_label="R1",
            text="t",
            text_hash=text_hash("t"),
            parent_id="R/9",
        )
    ]
    session = SessionFactory()
    try:
        with pytest.raises(CorpusValidationError):
            replace_corpus(session, bad)
        assert not session.new
    finally:
        session.rollback()
        session.close()
```

- [ ] **Step 10: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_store.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.corpus.store'`

- [ ] **Step 11: Write the store**

Create `packages/core/corpus/store.py`:

```python
from collections.abc import Iterable

from sqlalchemy import delete
from sqlalchemy.orm import Session

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.validation import validate_corpus


def replace_corpus(session: Session, nodes: Iterable[CorpusNode]) -> int:
    """Replace the stored corpus with `nodes` in the caller's transaction.

    Validates first, so an inconsistent corpus never reaches the database.
    The caller owns the transaction: commit to publish, roll back to discard.
    """
    rows = list(nodes)
    validate_corpus(rows)
    session.execute(delete(CorpusNode))
    session.add_all(rows)
    session.flush()
    return len(rows)
```

- [ ] **Step 12: Run the full suite, lint, and type-check**

Run: `.venv/bin/python -m pytest -q && .venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps`
Expected: all pass; `corpus_nodes` still has 0 rows afterwards

- [ ] **Step 13: Commit**

```bash
git add corpus-data packages/core/corpus tests/core/corpus
git commit -m "feat: add versioned corpus loader, validation, and store"
```

---

### Task 6: Citation resolver that fails closed

> **Revised after Task 4 review.** A provision may have several versions. The
> resolver returns the version whose `[effective_from, effective_to)` window
> contains the citation date, and raises if none does. The public call stays
> `resolve(id, as_of=...)`.

This is the safety gate. Drafting emits node IDs; this renders labels and
returns the text in force. An unknown ID, or a date that no version covers, must
raise — never degrade to "closest version".

**Files:**
- Create: `packages/core/corpus/resolver.py`
- Test: `tests/core/corpus/test_resolver.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/corpus/test_resolver.py`:

```python
from datetime import date

import pytest

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.resolver import (
    CitationResolutionError,
    InMemoryCitationResolver,
)


def _node(node_id: str, frm: date, to: date | None = None, label: str | None = None) -> CorpusNode:
    return CorpusNode(
        id=node_id,
        effective_from=frm,
        effective_to=to,
        instrument="act",
        citation_label=label or f"Label for {node_id}",
        text=f"Text of {label or node_id}",
        text_hash="0" * 64,
        parent_id=None,
    )


RESOLVER = InMemoryCitationResolver(
    [
        _node("RERA_ACT_2016/s18", date(2017, 5, 1)),
        _node("OLD_RULE/r5", date(2016, 5, 1), date(2019, 1, 1)),
        _node("MH_RULES/r18", date(2017, 5, 1), date(2019, 6, 1), "Rule 18 (original)"),
        _node("MH_RULES/r18", date(2019, 6, 1), None, "Rule 18 (as amended)"),
        _node("GAP_RULE/r1", date(2017, 1, 1), date(2018, 1, 1)),
        _node("GAP_RULE/r1", date(2019, 1, 1)),
    ]
)


def test_resolves_in_force_citation() -> None:
    assert RESOLVER.resolve("RERA_ACT_2016/s18", as_of=date(2024, 1, 1)) == (
        "Label for RERA_ACT_2016/s18"
    )


def test_unknown_id_raises() -> None:
    with pytest.raises(CitationResolutionError, match="unknown corpus node"):
        RESOLVER.resolve("RERA_ACT_2016/s99", as_of=date(2024, 1, 1))


def test_not_yet_in_force_raises() -> None:
    with pytest.raises(CitationResolutionError, match="not in force"):
        RESOLVER.resolve("RERA_ACT_2016/s18", as_of=date(2016, 10, 1))


def test_repealed_provision_raises() -> None:
    with pytest.raises(CitationResolutionError, match="not in force"):
        RESOLVER.resolve("OLD_RULE/r5", as_of=date(2020, 1, 1))


def test_window_end_is_exclusive() -> None:
    with pytest.raises(CitationResolutionError, match="not in force"):
        RESOLVER.resolve("OLD_RULE/r5", as_of=date(2019, 1, 1))


def test_amended_provision_resolves_to_the_version_in_force() -> None:
    assert RESOLVER.resolve("MH_RULES/r18", as_of=date(2018, 1, 1)) == "Rule 18 (original)"
    assert RESOLVER.resolve("MH_RULES/r18", as_of=date(2019, 6, 1)) == "Rule 18 (as amended)"
    assert RESOLVER.resolve("MH_RULES/r18", as_of=date(2025, 1, 1)) == "Rule 18 (as amended)"


def test_version_in_force_returns_that_versions_text() -> None:
    node = RESOLVER.version_in_force("MH_RULES/r18", as_of=date(2018, 1, 1))
    assert node.text == "Text of Rule 18 (original)"


def test_date_in_a_gap_between_versions_raises() -> None:
    with pytest.raises(CitationResolutionError, match="not in force on 2018-06-01"):
        RESOLVER.resolve("GAP_RULE/r1", as_of=date(2018, 6, 1))


def test_resolve_all_reports_every_failure() -> None:
    with pytest.raises(CitationResolutionError) as exc:
        RESOLVER.resolve_all(["RERA_ACT_2016/s18", "BAD/1", "BAD/2"], as_of=date(2024, 1, 1))
    assert "BAD/1" in str(exc.value)
    assert "BAD/2" in str(exc.value)


def test_resolve_all_returns_labels_in_order() -> None:
    labels = RESOLVER.resolve_all(["MH_RULES/r18", "RERA_ACT_2016/s18"], as_of=date(2020, 1, 1))
    assert labels == ["Rule 18 (as amended)", "Label for RERA_ACT_2016/s18"]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_resolver.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.corpus.resolver'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/corpus/resolver.py`:

```python
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date

from packages.core.corpus.models import CorpusNode


class CitationResolutionError(Exception):
    """A citation cannot be resolved. Drafting must never catch this and continue."""


def _window(node: CorpusNode) -> str:
    end = node.effective_to.isoformat() if node.effective_to else "open"
    return f"[{node.effective_from.isoformat()}, {end})"


class InMemoryCitationResolver:
    def __init__(self, nodes: Iterable[CorpusNode]) -> None:
        grouped: dict[str, list[CorpusNode]] = defaultdict(list)
        for node in nodes:
            grouped[node.id].append(node)
        self._versions = {
            node_id: sorted(versions, key=lambda v: v.effective_from)
            for node_id, versions in grouped.items()
        }

    def version_in_force(self, node_id: str, *, as_of: date) -> CorpusNode:
        versions = self._versions.get(node_id)
        if not versions:
            raise CitationResolutionError(f"unknown corpus node: {node_id}")
        for version in versions:
            starts = version.effective_from <= as_of
            not_ended = version.effective_to is None or as_of < version.effective_to
            if starts and not_ended:
                return version
        windows = ", ".join(_window(v) for v in versions)
        raise CitationResolutionError(
            f"{node_id} not in force on {as_of.isoformat()} (versions: {windows})"
        )

    def resolve(self, node_id: str, *, as_of: date) -> str:
        return self.version_in_force(node_id, as_of=as_of).citation_label

    def resolve_all(self, node_ids: Sequence[str], *, as_of: date) -> list[str]:
        labels: list[str] = []
        failures: list[str] = []
        for node_id in node_ids:
            try:
                labels.append(self.resolve(node_id, as_of=as_of))
            except CitationResolutionError as err:
                failures.append(str(err))
        if failures:
            raise CitationResolutionError("; ".join(failures))
        return labels
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/corpus/test_resolver.py -v`
Expected: 10 passed

- [ ] **Step 5: Lint, type-check, and commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/corpus/resolver.py tests/core/corpus/test_resolver.py
git commit -m "feat: add version-aware citation resolver that fails closed"
```

---

### Task 7: MCLR rate table

> **Revised after Task 4 review.** Register the model in
> `packages/core/models.py` (Alembic's env.py imports only that registry, and CI's
> `alembic check` fails if a model is missing). Use `--rev-id 0002`. Rates are
> stored as fractions (`0.1000` = 10%); a CHECK rejects values ≥ 1 so a
> percentage entered as `10.00` can never silently multiply interest a hundredfold.

**Files:**
- Create: `packages/core/relief/__init__.py`, `packages/core/relief/models.py`
- Modify: `packages/core/models.py`
- Create: `alembic/versions/0002_mclr_rates.py` (autogenerated)
- Test: `tests/core/relief/test_models.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/relief/test_models.py`:

```python
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from packages.core.db import session_scope
from packages.core.relief.models import MclrRate

TEST_DATE = date(1999, 1, 1)


def _cleanup() -> None:
    with session_scope() as session:
        session.execute(delete(MclrRate).where(MclrRate.effective_from == TEST_DATE))


def test_mclr_rate_roundtrip() -> None:
    try:
        with session_scope() as session:
            session.add(
                MclrRate(
                    effective_from=TEST_DATE,
                    annual_rate=Decimal("0.1000"),
                    source="SBI highest MCLR",
                )
            )
        with session_scope() as session:
            row = session.get(MclrRate, TEST_DATE)
            assert row is not None
            assert row.annual_rate == Decimal("0.1000")
    finally:
        _cleanup()


def test_rate_entered_as_a_percentage_is_rejected() -> None:
    try:
        with (
            pytest.raises(IntegrityError, match="rate_is_fraction"),
            session_scope() as session,
        ):
            session.add(
                MclrRate(effective_from=TEST_DATE, annual_rate=Decimal("10.00"), source="typo")
            )
    finally:
        _cleanup()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/relief/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.relief'`

- [ ] **Step 3: Write the model**

Create `packages/core/relief/models.py`:

```python
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base


class MclrRate(Base):
    """SBI highest MCLR, in force from `effective_from` until the next row.

    `annual_rate` is a fraction: 0.1000 means 10% per annum.
    """

    __tablename__ = "mclr_rates"
    __table_args__ = (
        CheckConstraint("annual_rate > 0 AND annual_rate < 1", name="rate_is_fraction"),
    )

    effective_from: Mapped[date] = mapped_column(Date, primary_key=True)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    source: Mapped[str] = mapped_column(String(256))
```

Create empty `packages/core/relief/__init__.py` and `tests/core/relief/__init__.py`.

- [ ] **Step 4: Register the model**

Add to `packages/core/models.py`:

```python
from packages.core.relief import models as relief_models  # noqa: F401
```

- [ ] **Step 5: Generate and apply the migration**

Run: `.venv/bin/alembic revision --autogenerate --rev-id 0002 -m "mclr_rates"`
Inspect it: it must create only `mclr_rates` (PK `pk_mclr_rates`, CHECK
`ck_mclr_rates_rate_is_fraction`) and must not touch `corpus_nodes`.
Then: `.venv/bin/ruff check --fix . && .venv/bin/ruff format .`
Then: `.venv/bin/alembic upgrade head && .venv/bin/alembic check`
Expected: `No new upgrade operations detected.`

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/relief/test_models.py -v`
Expected: 2 passed

- [ ] **Step 7: Commit**

```bash
.venv/bin/mypy packages apps
git add packages/core/relief packages/core/models.py alembic/versions tests/core/relief
git commit -m "feat: add MCLR rate table with fraction guard"
```

---

### Task 8: Rate-period splitting

Pure function, no database. Splits a date span into contiguous periods, each with
the annual rate in force. This is where MCLR movement is handled.

**Files:**
- Create: `packages/core/relief/rate_periods.py`
- Test: `tests/core/relief/test_rate_periods.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/relief/test_rate_periods.py`:

```python
from datetime import date
from decimal import Decimal
from itertools import pairwise

import pytest

from packages.core.relief.rate_periods import (
    RateChange,
    RatePeriod,
    split_into_rate_periods,
)

RATES = [
    RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),
    RateChange(effective_from=date(2021, 7, 1), mclr=Decimal("0.1100")),
]
SPREAD = Decimal("0.02")


def test_single_period_when_no_rate_change_in_span() -> None:
    periods = split_into_rate_periods(
        date(2021, 1, 1), date(2021, 7, 1), RATES, SPREAD
    )
    assert periods == [
        RatePeriod(date(2021, 1, 1), date(2021, 7, 1), Decimal("0.1200"))
    ]


def test_splits_at_rate_change() -> None:
    periods = split_into_rate_periods(
        date(2021, 1, 1), date(2022, 1, 1), RATES, SPREAD
    )
    assert periods == [
        RatePeriod(date(2021, 1, 1), date(2021, 7, 1), Decimal("0.1200")),
        RatePeriod(date(2021, 7, 1), date(2022, 1, 1), Decimal("0.1300")),
    ]


def test_periods_are_contiguous_and_cover_the_span() -> None:
    periods = split_into_rate_periods(
        date(2021, 1, 1), date(2022, 1, 1), RATES, SPREAD
    )
    assert periods[0].start == date(2021, 1, 1)
    assert periods[-1].end == date(2022, 1, 1)
    for earlier, later in pairwise(periods):
        assert earlier.end == later.start


def test_empty_span_returns_no_periods() -> None:
    assert split_into_rate_periods(date(2021, 1, 1), date(2021, 1, 1), RATES, SPREAD) == []


def test_end_before_start_raises() -> None:
    with pytest.raises(ValueError, match="end must not precede start"):
        split_into_rate_periods(date(2021, 6, 1), date(2021, 1, 1), RATES, SPREAD)


def test_span_starting_before_first_known_rate_raises() -> None:
    with pytest.raises(ValueError, match="no MCLR rate known"):
        split_into_rate_periods(date(2019, 1, 1), date(2020, 6, 1), RATES, SPREAD)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/core/relief/test_rate_periods.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.relief.rate_periods'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/relief/rate_periods.py`:

```python
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise


@dataclass(frozen=True)
class RateChange:
    """An MCLR value in force from `effective_from` until the next change."""

    effective_from: date
    mclr: Decimal


@dataclass(frozen=True)
class RatePeriod:
    """Half-open interval [start, end) carrying one applicable annual rate."""

    start: date
    end: date
    annual_rate: Decimal

    @property
    def days(self) -> int:
        return (self.end - self.start).days


def split_into_rate_periods(
    start: date,
    end: date,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> list[RatePeriod]:
    if end < start:
        raise ValueError("end must not precede start")
    if start == end:
        return []
    if not rates:
        raise ValueError("no MCLR rate known for the requested span")

    ordered = sorted(rates, key=lambda r: r.effective_from)
    if start < ordered[0].effective_from:
        raise ValueError(
            f"no MCLR rate known on {start.isoformat()}; "
            f"earliest known is {ordered[0].effective_from.isoformat()}"
        )

    boundaries = [start]
    boundaries.extend(r.effective_from for r in ordered if start < r.effective_from < end)
    boundaries.append(end)

    periods: list[RatePeriod] = []
    for period_start, period_end in pairwise(boundaries):
        applicable = max(
            (r for r in ordered if r.effective_from <= period_start),
            key=lambda r: r.effective_from,
        )
        periods.append(
            RatePeriod(period_start, period_end, applicable.mclr + spread)
        )
    return periods
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/core/relief/test_rate_periods.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add packages/core/relief/rate_periods.py tests/core/relief/test_rate_periods.py
git commit -m "feat: split date spans into MCLR rate periods"
```

---

### Task 9: Per-tranche interest calculator

Interest accrues on each payment tranche from its own payment date, across
successive rate periods. Actual/365 day count. Emits a full working.

**Files:**
- Create: `packages/core/relief/interest.py`
- Test: `tests/core/relief/test_interest.py`

- [ ] **Step 1: Write the failing test**

Expected values below are hand-computed. `1,000,000 x 12% x 365/365 = 120,000.00`.
For the split case: `1,000,000 x 12% x 181/365 = 59,506.85` plus
`1,000,000 x 13% x 184/365 = 65,534.25`, totalling `125,041.10`.

Create `tests/core/relief/test_interest.py`:

```python
from datetime import date
from decimal import Decimal

import pytest

from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

FLAT = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]
STEPPED = [
    RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),
    RateChange(effective_from=date(2021, 7, 1), mclr=Decimal("0.1100")),
]
SPREAD = Decimal("0.02")


def test_single_tranche_flat_rate_full_year() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("120000.00")
    assert result.total_principal == Decimal("1000000")


def test_single_tranche_across_rate_change() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("125041.10")


def test_working_shows_every_rate_period() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert len(result.lines) == 2
    assert result.lines[0].days == 181
    assert result.lines[0].annual_rate == Decimal("0.1200")
    assert result.lines[0].interest == Decimal("59506.85")
    assert result.lines[1].days == 184
    assert result.lines[1].annual_rate == Decimal("0.1300")
    assert result.lines[1].interest == Decimal("65534.25")


def test_multiple_tranches_sum() -> None:
    result = compute_interest(
        tranches=[
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000")),
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000")),
        ],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("240000.00")
    assert result.total_principal == Decimal("2000000")


def test_tranche_paid_after_cutoff_accrues_nothing() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2023, 1, 1), amount=Decimal("500000"))],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("0.00")
    assert result.lines == []


def test_negative_amount_raises() -> None:
    with pytest.raises(ValueError, match="tranche amount must be positive"):
        compute_interest(
            tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("-1"))],
            until=date(2022, 1, 1),
            rates=FLAT,
            spread=SPREAD,
        )
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/core/relief/test_interest.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.relief.interest'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/relief/interest.py`:

```python
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from packages.core.relief.rate_periods import RateChange, split_into_rate_periods

DAY_COUNT_BASIS = Decimal("365")
PAISA = Decimal("0.01")


@dataclass(frozen=True)
class Tranche:
    paid_on: date
    amount: Decimal


@dataclass(frozen=True)
class InterestLine:
    """One tranche's accrual across one rate period — an annexable working."""

    paid_on: date
    principal: Decimal
    start: date
    end: date
    days: int
    annual_rate: Decimal
    interest: Decimal


@dataclass(frozen=True)
class InterestComputation:
    total_principal: Decimal
    total_interest: Decimal
    until: date
    lines: list[InterestLine] = field(default_factory=list)


def _round(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def compute_interest(
    *,
    tranches: Sequence[Tranche],
    until: date,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> InterestComputation:
    for tranche in tranches:
        if tranche.amount <= 0:
            raise ValueError("tranche amount must be positive")

    lines: list[InterestLine] = []
    for tranche in tranches:
        if tranche.paid_on >= until:
            continue
        for period in split_into_rate_periods(tranche.paid_on, until, rates, spread):
            interest = _round(
                tranche.amount
                * period.annual_rate
                * Decimal(period.days)
                / DAY_COUNT_BASIS
            )
            lines.append(
                InterestLine(
                    paid_on=tranche.paid_on,
                    principal=tranche.amount,
                    start=period.start,
                    end=period.end,
                    days=period.days,
                    annual_rate=period.annual_rate,
                    interest=interest,
                )
            )

    return InterestComputation(
        total_principal=sum((t.amount for t in tranches), Decimal("0")),
        total_interest=_round(sum((line.interest for line in lines), Decimal("0"))),
        until=until,
        lines=lines,
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/core/relief/test_interest.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add packages/core/relief/interest.py tests/core/relief/test_interest.py
git commit -m "feat: add per-tranche interest calculator with full working"
```

---

### Task 10: Possession delay computation

**Files:**
- Create: `packages/core/relief/delay.py`
- Test: `tests/core/relief/test_delay.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/relief/test_delay.py`:

```python
from datetime import date

import pytest

from packages.core.relief.delay import DelayStatus, compute_delay


def test_delay_measured_from_promised_date_plus_grace() -> None:
    result = compute_delay(
        promised_date=date(2020, 12, 31),
        grace_period_months=6,
        possession_given_on=None,
        as_of=date(2022, 6, 30),
    )
    assert result.status is DelayStatus.DELAYED
    assert result.effective_due_date == date(2021, 6, 30)
    assert result.delay_days == 365


def test_no_delay_before_effective_due_date() -> None:
    result = compute_delay(
        promised_date=date(2025, 12, 31),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.NOT_YET_DUE
    assert result.delay_days == 0


def test_possession_given_late_measures_to_handover() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2022, 1, 1),
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_LATE
    assert result.delay_days == 365


def test_possession_given_on_time() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2020, 12, 1),
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_ON_TIME
    assert result.delay_days == 0


def test_grace_period_month_arithmetic_clamps_to_month_end() -> None:
    result = compute_delay(
        promised_date=date(2020, 8, 31),
        grace_period_months=6,
        possession_given_on=None,
        as_of=date(2021, 3, 1),
    )
    assert result.effective_due_date == date(2021, 2, 28)


def test_negative_grace_period_raises() -> None:
    with pytest.raises(ValueError, match="grace period must not be negative"):
        compute_delay(
            promised_date=date(2021, 1, 1),
            grace_period_months=-1,
            possession_given_on=None,
            as_of=date(2022, 1, 1),
        )
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/core/relief/test_delay.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.relief.delay'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/relief/delay.py`:

```python
import calendar
from dataclasses import dataclass
from datetime import date
from enum import Enum


class DelayStatus(Enum):
    NOT_YET_DUE = "not_yet_due"
    DELAYED = "delayed"
    DELIVERED_LATE = "delivered_late"
    DELIVERED_ON_TIME = "delivered_on_time"


@dataclass(frozen=True)
class DelayResult:
    status: DelayStatus
    effective_due_date: date
    delay_days: int
    measured_to: date


def add_months(anchor: date, months: int) -> date:
    """Add calendar months, clamping to the last valid day of the target month."""
    total = anchor.month - 1 + months
    year = anchor.year + total // 12
    month = total % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def compute_delay(
    *,
    promised_date: date,
    grace_period_months: int,
    possession_given_on: date | None,
    as_of: date,
) -> DelayResult:
    if grace_period_months < 0:
        raise ValueError("grace period must not be negative")

    due = add_months(promised_date, grace_period_months)

    if possession_given_on is not None:
        if possession_given_on <= due:
            return DelayResult(DelayStatus.DELIVERED_ON_TIME, due, 0, possession_given_on)
        return DelayResult(
            DelayStatus.DELIVERED_LATE,
            due,
            (possession_given_on - due).days,
            possession_given_on,
        )

    if as_of <= due:
        return DelayResult(DelayStatus.NOT_YET_DUE, due, 0, as_of)
    return DelayResult(DelayStatus.DELAYED, due, (as_of - due).days, as_of)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/core/relief/test_delay.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add packages/core/relief/delay.py tests/core/relief/test_delay.py
git commit -m "feat: add possession delay computation with grace period handling"
```

---

### Task 11: Golden-case fixture harness

> **Revised after Task 9 review.** s.18 gives the allottee an election, and the
> two remedies produce different figures: **withdrawal** (refund of amounts paid
> plus interest from each payment date) and **stay in the project** (interest for
> every month of delay, running from the effective possession due date). Every
> golden case locks BOTH figures, so a change that silently swaps one remedy for
> the other fails CI.

The regression suite that lets you change prompts, corpus, or calculators without
silently breaking rupee figures. A one-rupee drift fails CI.

**Files:**
- Create: `tests/fixtures/cases/case_001_flat_rate_delay.yaml`
- Create: `tests/fixtures/cases/case_002_delivered_late.yaml`
- Create: `tests/fixtures/cases/case_003_two_tranches_rate_change.yaml`
- Create: `tests/fixtures/cases/case_004_not_yet_due.yaml`
- Create: `tests/golden/__init__.py`, `tests/golden/test_golden_cases.py`

- [ ] **Step 1: Create the four fixtures**

Every `expected` figure below was computed by hand and is independently verified.
`until` is always the case's `measured_to` (the handover date when possession was
given, otherwise the assessment date).

`tests/fixtures/cases/case_001_flat_rate_delay.yaml`:

```yaml
name: "Flat rate, single tranche, possession still not given"
description: >-
  Rs 10,00,000 paid on 2021-01-01. Possession promised 2020-12-31 with a 6 month
  grace period, so due 2021-06-30. No possession as of 2022-01-01: 185 days late.
  Withdrawal interest runs 365 days from payment; delay interest runs 185 days
  from the due date.
inputs:
  promised_date: 2020-12-31
  grace_period_months: 6
  possession_given_on: null
  as_of: 2022-01-01
  spread: "0.02"
  rates:
    - effective_from: 2020-01-01
      mclr: "0.1000"
  tranches:
    - paid_on: 2021-01-01
      amount: "1000000"
expected:
  delay_status: delayed
  has_claim: true
  effective_due_date: 2021-06-30
  delay_days: 185
  measured_to: 2022-01-01
  total_principal: "1000000"
  withdrawal_interest: "120000.00"
  delay_interest: "60821.92"
```

`tests/fixtures/cases/case_002_delivered_late.yaml`:

```yaml
name: "Possession delivered late, single rate"
description: >-
  Rs 20,00,000 paid on 2019-01-01. Possession promised 2019-12-31, no grace.
  Handed over 2020-12-31 — 366 days late (2020 is a leap year). Interest is
  measured to the handover date, not to the later assessment date.
inputs:
  promised_date: 2019-12-31
  grace_period_months: 0
  possession_given_on: 2020-12-31
  as_of: 2021-06-01
  spread: "0.02"
  rates:
    - effective_from: 2019-01-01
      mclr: "0.0900"
  tranches:
    - paid_on: 2019-01-01
      amount: "2000000"
expected:
  delay_status: delivered_late
  has_claim: true
  effective_due_date: 2019-12-31
  delay_days: 366
  measured_to: 2020-12-31
  total_principal: "2000000"
  withdrawal_interest: "440000.00"
  delay_interest: "220602.74"
```

`tests/fixtures/cases/case_003_two_tranches_rate_change.yaml`:

```yaml
name: "Two tranches spanning an MCLR change"
description: >-
  Rs 5,00,000 paid 2021-01-01 and Rs 3,00,000 paid 2021-10-01. Possession due
  2021-03-31, none given as of 2022-01-01: 276 days late. MCLR rises from 10% to
  11% on 2021-07-01, so the effective rate goes 12% -> 13%. The second tranche was
  paid after the due date, so it accrues from its own payment date under both
  remedies.
inputs:
  promised_date: 2021-03-31
  grace_period_months: 0
  possession_given_on: null
  as_of: 2022-01-01
  spread: "0.02"
  rates:
    - effective_from: 2020-01-01
      mclr: "0.1000"
    - effective_from: 2021-07-01
      mclr: "0.1100"
  tranches:
    - paid_on: 2021-01-01
      amount: "500000"
    - paid_on: 2021-10-01
      amount: "300000"
expected:
  delay_status: delayed
  has_claim: true
  effective_due_date: 2021-03-31
  delay_days: 276
  measured_to: 2022-01-01
  total_principal: "800000"
  withdrawal_interest: "72350.68"
  delay_interest: "57720.55"
```

`tests/fixtures/cases/case_004_not_yet_due.yaml`:

```yaml
name: "Possession not yet due"
description: >-
  Payments made, but the promised date plus grace has not arrived. No s.18 claim,
  so no interest figures are asserted.
inputs:
  promised_date: 2030-01-01
  grace_period_months: 6
  possession_given_on: null
  as_of: 2026-01-01
  spread: "0.02"
  rates:
    - effective_from: 2020-01-01
      mclr: "0.1000"
  tranches:
    - paid_on: 2021-01-01
      amount: "1000000"
expected:
  delay_status: not_yet_due
  has_claim: false
  effective_due_date: 2030-07-01
  delay_days: 0
  measured_to: 2026-01-01
  total_principal: "1000000"
  withdrawal_interest: null
  delay_interest: null
```

- [ ] **Step 2: Write the failing harness**

Create `tests/golden/test_golden_cases.py`:

```python
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from packages.core.relief.delay import compute_delay
from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

CASE_DIR = Path("tests/fixtures/cases")
CASE_FILES = sorted(CASE_DIR.glob("*.yaml"))


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _rates(inputs: dict[str, Any]) -> list[RateChange]:
    return [
        RateChange(effective_from=r["effective_from"], mclr=Decimal(r["mclr"]))
        for r in inputs["rates"]
    ]


def _tranches(inputs: dict[str, Any]) -> list[Tranche]:
    return [
        Tranche(paid_on=t["paid_on"], amount=Decimal(t["amount"]))
        for t in inputs["tranches"]
    ]


def test_at_least_one_golden_case_exists() -> None:
    assert CASE_FILES, "golden case suite must not be empty"


def test_fixture_dates_parse_as_dates() -> None:
    case = _load(CASE_FILES[0])
    assert isinstance(case["inputs"]["promised_date"], date)


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_golden_case(path: Path) -> None:
    case = _load(path)
    inputs, expected = case["inputs"], case["expected"]

    delay = compute_delay(
        promised_date=inputs["promised_date"],
        grace_period_months=inputs["grace_period_months"],
        possession_given_on=inputs["possession_given_on"],
        as_of=inputs["as_of"],
    )
    assert delay.status.value == expected["delay_status"]
    assert delay.has_claim is expected["has_claim"]
    assert delay.effective_due_date == expected["effective_due_date"]
    assert delay.delay_days == expected["delay_days"]
    assert delay.measured_to == expected["measured_to"]

    common = {
        "tranches": _tranches(inputs),
        "until": delay.measured_to,
        "rates": _rates(inputs),
        "spread": Decimal(inputs["spread"]),
    }

    if not delay.has_claim:
        assert expected["withdrawal_interest"] is None
        assert expected["delay_interest"] is None
        return

    withdrawal = compute_interest(**common)
    delay_interest = compute_interest(**common, accrue_from=delay.effective_due_date)

    assert withdrawal.total_principal == Decimal(expected["total_principal"])
    assert withdrawal.total_interest == Decimal(expected["withdrawal_interest"])
    assert delay_interest.total_interest == Decimal(expected["delay_interest"])

    # The annexed working must add up to the figure that is pleaded.
    assert sum(line.interest for line in withdrawal.lines) == withdrawal.total_interest
    assert sum(line.interest for line in delay_interest.lines) == delay_interest.total_interest


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_delay_interest_never_exceeds_withdrawal_interest(path: Path) -> None:
    """Delay interest starts no earlier than withdrawal interest, so it is never larger."""
    case = _load(path)
    inputs, expected = case["inputs"], case["expected"]
    if not expected["has_claim"]:
        pytest.skip("no claim")
    assert Decimal(expected["delay_interest"]) <= Decimal(expected["withdrawal_interest"])
```

Create empty `tests/golden/__init__.py`.

- [ ] **Step 3: Run the harness**

Run: `.venv/bin/python -m pytest tests/golden -v`
Expected: 10 passed (2 + 4 parametrised + 4 parametrised)

- [ ] **Step 4: Prove the harness catches drift — do not skip**

Temporarily change `expected.delay_interest` in `case_001_flat_rate_delay.yaml` to
`"60821.93"` (one paisa).
Run: `.venv/bin/python -m pytest tests/golden -q`
Expected: FAIL on `case_001_flat_rate_delay`. **Revert the fixture.**

Then temporarily change the harness so `delay_interest` is computed WITHOUT
`accrue_from` (i.e. the withdrawal figure used for both).
Run: `.venv/bin/python -m pytest tests/golden -q`
Expected: FAIL on cases 001, 002 and 003 — this is the remedy-swap the suite exists
to catch. **Revert the harness.**

- [ ] **Step 5: Commit**

```bash
git add tests/fixtures tests/golden
git commit -m "test: add golden cases locking both s.18 remedies"
```

---

### Task 12: Stage 0 triage service

> **Revised after Task 9 review.** s.18 gives the allottee an ELECTION, and the two
> remedies produce materially different figures. Triage must present both, clearly
> labelled — never one number that silently implies the larger remedy. It must also
> disclose that it treats the whole amount paid as if paid on the first payment
> date, which overstates interest compared with a full receipt-by-receipt analysis.

Free tier: no documents, no LLM on the critical path. Composes the deterministic
pieces into the product's public surface.

**Files:**
- Create: `packages/core/triage.py`
- Modify: `apps/api/main.py`
- Test: `tests/core/test_triage.py`, `tests/api/test_triage_endpoint.py`

- [ ] **Step 1: Write the failing test**

Create `tests/core/test_triage.py`:

```python
from datetime import date
from decimal import Decimal

from packages.core.relief.rate_periods import RateChange
from packages.core.triage import TriageInput, run_triage

FLAT = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]
OLDER = [RateChange(effective_from=date(2019, 1, 1), mclr=Decimal("0.0900"))]
SPREAD = Decimal("0.02")

DELAYED = TriageInput(
    rera_no="P51700000001",
    promised_date=date(2020, 12, 31),
    grace_period_months=6,
    possession_given_on=None,
    total_paid=Decimal("1000000"),
    first_payment_on=date(2021, 1, 1),
    as_of=date(2022, 1, 1),
)


def _by_remedy(result: object, remedy: str) -> object:
    return next(r for r in result.remedies if r.remedy == remedy)  # type: ignore[attr-defined]


def test_triage_reports_the_delay() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert result.is_delayed is True
    assert result.delay_days == 185
    assert result.effective_due_date == date(2021, 6, 30)
    assert result.candidate_modules == ("mh.s18.possession_delay",)


def test_triage_offers_both_section_18_remedies() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert [r.remedy for r in result.remedies] == ["withdraw", "stay"]

    withdraw = _by_remedy(result, "withdraw")
    assert withdraw.interest == Decimal("120000.00")
    assert withdraw.amount_claimable == Decimal("1120000.00")

    stay = _by_remedy(result, "stay")
    assert stay.interest == Decimal("60821.92")
    assert stay.amount_claimable == Decimal("60821.92")


def test_stay_interest_never_exceeds_withdrawal_interest() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert _by_remedy(result, "stay").interest <= _by_remedy(result, "withdraw").interest


def test_delivered_late_measures_to_the_handover_date() -> None:
    result = run_triage(
        TriageInput(
            rera_no="P51700000002",
            promised_date=date(2019, 12, 31),
            grace_period_months=0,
            possession_given_on=date(2020, 12, 31),
            total_paid=Decimal("2000000"),
            first_payment_on=date(2019, 1, 1),
            as_of=date(2021, 6, 1),
        ),
        rates=OLDER,
        spread=SPREAD,
    )
    assert result.delay_days == 366
    assert _by_remedy(result, "withdraw").interest == Decimal("440000.00")
    assert _by_remedy(result, "stay").interest == Decimal("220602.74")


def test_triage_reports_no_claim_when_not_yet_due() -> None:
    result = run_triage(
        TriageInput(
            rera_no="P51700000003",
            promised_date=date(2030, 1, 1),
            grace_period_months=0,
            possession_given_on=None,
            total_paid=Decimal("1000000"),
            first_payment_on=date(2021, 1, 1),
            as_of=date(2022, 1, 1),
        ),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.is_delayed is False
    assert result.delay_days == 0
    assert result.remedies == ()
    assert result.candidate_modules == ()


def test_triage_always_returns_checklist_disclaimer_and_basis() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert "Registered agreement for sale" in result.document_checklist
    assert result.disclaimer.startswith("This is not legal advice")
    assert "first payment" in result.estimate_basis
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/core/test_triage.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'packages.core.triage'`

- [ ] **Step 3: Write the implementation**

Create `packages/core/triage.py`:

```python
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from packages.core.relief.delay import compute_delay
from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

DISCLAIMER = (
    "This is not legal advice. RERA AI is a self-help document preparation and "
    "information tool. These figures are indicative, based only on what you "
    "entered, and are not a prediction of what any authority will award."
)

ESTIMATE_BASIS = (
    "This estimate treats the whole amount you have paid as if it were paid on "
    "your first payment date. A full analysis computes interest receipt by "
    "receipt, which usually gives a lower figure."
)

WITHDRAW_DESCRIPTION = (
    "Withdraw from the project: a refund of what you have paid, with interest "
    "from the date of each payment (section 18(1))."
)

STAY_DESCRIPTION = (
    "Continue in the project: interest for every month of delay, from the date "
    "possession fell due until you get possession (proviso to section 18(1))."
)

DOCUMENT_CHECKLIST = (
    "Registered agreement for sale",
    "All payment receipts and bank statements",
    "Allotment letter",
    "Builder correspondence (email and WhatsApp)",
    "Brochure and advertisements relied on",
    "Possession letter or occupancy certificate, if received",
)


@dataclass(frozen=True)
class TriageInput:
    rera_no: str
    promised_date: date
    grace_period_months: int
    possession_given_on: date | None
    total_paid: Decimal
    first_payment_on: date
    as_of: date


@dataclass(frozen=True)
class RemedyEstimate:
    """One of the two elections open to an allottee under section 18."""

    remedy: str  # "withdraw" | "stay"
    description: str
    interest: Decimal
    amount_claimable: Decimal


@dataclass(frozen=True)
class TriageResult:
    is_delayed: bool
    delay_days: int
    effective_due_date: date
    total_paid: Decimal
    remedies: tuple[RemedyEstimate, ...] = ()
    candidate_modules: tuple[str, ...] = ()
    document_checklist: tuple[str, ...] = DOCUMENT_CHECKLIST
    estimate_basis: str = ESTIMATE_BASIS
    disclaimer: str = DISCLAIMER


def run_triage(
    data: TriageInput,
    *,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> TriageResult:
    """Free-tier assessment from a handful of user-entered facts.

    Runs no document processing and calls no language model. When possession is
    late it returns BOTH section 18 remedies, because the choice between them is
    the allottee's and they yield different amounts.
    """
    delay = compute_delay(
        promised_date=data.promised_date,
        grace_period_months=data.grace_period_months,
        possession_given_on=data.possession_given_on,
        as_of=data.as_of,
    )

    if not delay.has_claim:
        return TriageResult(
            is_delayed=False,
            delay_days=0,
            effective_due_date=delay.effective_due_date,
            total_paid=data.total_paid,
        )

    tranches = [Tranche(paid_on=data.first_payment_on, amount=data.total_paid)]
    withdrawal = compute_interest(
        tranches=tranches, until=delay.measured_to, rates=rates, spread=spread
    )
    staying = compute_interest(
        tranches=tranches,
        until=delay.measured_to,
        rates=rates,
        spread=spread,
        accrue_from=delay.effective_due_date,
    )

    return TriageResult(
        is_delayed=True,
        delay_days=delay.delay_days,
        effective_due_date=delay.effective_due_date,
        total_paid=data.total_paid,
        remedies=(
            RemedyEstimate(
                remedy="withdraw",
                description=WITHDRAW_DESCRIPTION,
                interest=withdrawal.total_interest,
                amount_claimable=data.total_paid + withdrawal.total_interest,
            ),
            RemedyEstimate(
                remedy="stay",
                description=STAY_DESCRIPTION,
                interest=staying.total_interest,
                amount_claimable=staying.total_interest,
            ),
        ),
        candidate_modules=("mh.s18.possession_delay",),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/core/test_triage.py -v`
Expected: 6 passed

- [ ] **Step 5: Write the failing endpoint test**

Create `tests/api/test_triage_endpoint.py`:

```python
from fastapi.testclient import TestClient

from apps.api.main import app

client = TestClient(app)

REQUEST = {
    "rera_no": "P51700000001",
    "promised_date": "2020-12-31",
    "grace_period_months": 6,
    "possession_given_on": None,
    "total_paid": "1000000",
    "first_payment_on": "2021-01-01",
    "as_of": "2022-01-01",
}


def test_triage_endpoint_returns_both_remedies() -> None:
    response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 200
    body = response.json()
    assert body["is_delayed"] is True
    assert body["delay_days"] == 185
    assert body["effective_due_date"] == "2021-06-30"

    remedies = {r["remedy"]: r for r in body["remedies"]}
    assert remedies["withdraw"]["interest"] == "120000.00"
    assert remedies["withdraw"]["amount_claimable"] == "1120000.00"
    assert remedies["stay"]["interest"] == "60821.92"

    assert body["disclaimer"].startswith("This is not legal advice")
    assert "first payment" in body["estimate_basis"]


def test_triage_endpoint_rejects_a_bad_request() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "grace_period_months": -1})
    assert response.status_code == 422
```

- [ ] **Step 6: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/api/test_triage_endpoint.py -v`
Expected: FAIL — 404, route not registered

- [ ] **Step 7: Add the endpoint**

Replace `apps/api/main.py` with:

```python
from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from pydantic import BaseModel, Field

from packages.core.relief.rate_periods import RateChange
from packages.core.settings import settings
from packages.core.triage import TriageInput, TriageResult, run_triage

app = FastAPI(title="RERA AI API")

# Seeded MCLR history. Plan 2 replaces this with the mclr_rates table.
_RATES = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]


class TriageRequest(BaseModel):
    rera_no: str
    promised_date: date
    grace_period_months: int = Field(ge=0, le=120)
    possession_given_on: date | None
    total_paid: Decimal = Field(gt=0)
    first_payment_on: date
    as_of: date


class RemedyResponse(BaseModel):
    remedy: str
    description: str
    interest: Decimal
    amount_claimable: Decimal


class TriageResponse(BaseModel):
    is_delayed: bool
    delay_days: int
    effective_due_date: date
    total_paid: Decimal
    remedies: list[RemedyResponse]
    candidate_modules: list[str]
    document_checklist: list[str]
    estimate_basis: str
    disclaimer: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/triage", response_model=TriageResponse)
def triage(request: TriageRequest) -> TriageResult:
    return run_triage(
        TriageInput(**request.model_dump()),
        rates=_RATES,
        spread=Decimal(settings.interest_spread_over_mclr),
    )
```

- [ ] **Step 8: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all tests pass

- [ ] **Step 9: Lint, type-check, and commit**

```bash
.venv/bin/ruff format . && .venv/bin/ruff check . && .venv/bin/mypy packages apps
git add packages/core/triage.py apps/api/main.py tests
git commit -m "feat: add Stage 0 triage presenting both s.18 remedies"
```

- [ ] **Step 10: Confirm CI is green**

Run: `gh run watch`
Expected: `success`

---

## Definition of Done for Plan 1

- [ ] `docker compose -f infra/docker-compose.yml up -d` brings up a healthy stack
- [ ] `GET /health` returns `{"status": "ok"}`
- [ ] `POST /v1/triage` returns indicative delay and interest figures
- [ ] Corpus loads from YAML with stable hierarchical IDs and parent links
- [ ] Citation resolver raises on unknown, not-yet-in-force, and repealed IDs
- [ ] Interest is computed per tranche across MCLR rate periods, with a full working
- [ ] Both s.18 remedies are computed distinctly: withdrawal interest from each
      payment date, delay interest from the effective possession due date
- [ ] Golden-case harness is proven to fail on a one-rupee drift AND on a
      remedy swap
- [ ] CI runs ruff, mypy, and pytest on every push, and is green

## Parallel Non-Code Track

These run alongside and have external lead times. Start them on day 1.

- [ ] **Day 1** — Begin Pvt Ltd incorporation
- [ ] **Day 1** — Begin DLT registration for OTP SMS (~2 week lead time)
- [ ] **Day 1** — Register the domain
- [ ] **Day 2** — Approach MahaRERA-practising advocates; brief and engage advocate #1
- [ ] **Day 3** — Review MahaRERA robots.txt and terms of use; record findings in `docs/`
- [ ] **Day 4** — Obtain current SBI highest MCLR history and seed `mclr_rates`
- [ ] **Day 5** — Confirm the prescribed interest spread against current Maharashtra rules
- [ ] **Day 8** — Obtain professional indemnity insurance quotes

## Handoff to Plan 2

Carried forward from Plan 1 reviews, to be addressed in Plan 2:

- Replace the seeded `_RATES` in `apps/api/main.py` with the `mclr_rates` table,
  and add the monthly SBI MCLR ingestion job.
- Decide how corrections to an already-entered MCLR rate are recorded; today a
  correction overwrites the row and only `recorded_at` changes.
- `replace_corpus` deletes and reinserts everything. Before embeddings or stored
  citations exist, move to a diff-upsert keyed on `(id, effective_from)` that
  re-embeds only when `text_hash` changes, and never hard-deletes a cited version.
- Add a `scripts/load_corpus.py` entry point: `replace_corpus` and the resolver are
  built and tested, but nothing yet loads `corpus-data/` into a running database.
- The API's `ValueError` -> 422 handler returns core error text verbatim. Before real
  traffic, map domain errors to user-facing messages instead.
- Triage bounds `as_of` by today in Asia/Kolkata (done in Plan 1); later stages that
  compute 'today' must use the same `today_ist()` rather than server-local time.
- Every item in `docs/legal-verification.md` must be confirmed by the retained
  advocate before launch.

Plan 2 (Ingestion & Document Processing) begins from a green Plan 1 and adds:
upload with ClamAV scanning, R2 storage with per-case envelope encryption, PyMuPDF
text extraction with PaddleOCR fallback, chunking, and the WhatsApp and `.eml`
parsers.
