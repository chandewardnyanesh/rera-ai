# RERA AI

Turns an Indian homebuyer's documents and problem into an evidence-backed,
filing-ready RERA case — and guides them from discovery to resolution.

**Launch jurisdiction:** MahaRERA (Maharashtra)
**Status:** Pre-development. Design approved 2026-09-08.

## Design

The full specification lives at
[`docs/superpowers/specs/2026-09-08-rera-ai-design.md`](docs/superpowers/specs/2026-09-08-rera-ai-design.md).

## Core architectural commitment

**Deterministic spine, LLM reasoning bounded by it.**

- Extraction is LLM-driven but every field carries a verbatim source quote.
- The user confirms every fact before any analysis runs.
- No module may read an unconfirmed fact.
- Relief computation is pure code, never a language model.
- Drafting emits corpus node IDs, never citation strings. If an ID does not
  resolve as in force on the relevant date, **the draft build fails**.

## Positioning

A self-help document preparation and information tool — not a legal advisor.
No outcome predictions. No probability of success. The user is the author of
their own complaint.

## Local development

Requires Docker (Colima or Docker Desktop) and Python 3.12.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
# First run: ClamAV downloads its signature database, which can take several
# minutes; the api container waits for ClamAV to be healthy.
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

Every published port is bound to `127.0.0.1` only — nothing in the stack
listens on all interfaces, even locally.

To exercise the full stack as it will run in front of real traffic, also
bring up `api` and `caddy`:

```bash
docker compose -f infra/docker-compose.yml up -d api caddy
```

and reach the API through Caddy at `http://127.0.0.1:8080` instead of the
api container's own port. Caddy enforces a 26 MiB request body limit (just above the app's 25 MiB cap
plus multipart overhead) before
the request reaches the app — the app's own 25 MB upload cap is a backstop
for the cases a proxy limit can't cover (e.g. Content-Length is checked by
the app before any proxy-level streaming limit can react, so for an
ordinary upload with a declared length the app's own check usually answers
first; Caddy's limit is what catches a chunked upload with no declared
length).
