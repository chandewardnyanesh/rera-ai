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
    corrections: tuple[str, ...] = ()


def load_rate_changes(session: Session) -> list[RateChange]:
    """Stored MCLR history, oldest first, in the form the interest engine takes."""
    rows = session.scalars(select(MclrRate).order_by(MclrRate.effective_from)).all()
    return [RateChange(effective_from=r.effective_from, mclr=r.annual_rate) for r in rows]


def read_rates_csv(path: Path) -> list[RateRow]:
    """Parse and validate a curated MCLR CSV. Reports every bad line at once."""
    rows: list[RateRow] = []
    problems: list[str] = []
    try:
        handle_cm = path.open(newline="", encoding="utf-8-sig")
    except OSError as err:
        raise RateImportError(f"{path}: {err}") from err
    with handle_cm as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != CSV_COLUMNS:
            raise RateImportError(f"{path}: header must be exactly {','.join(CSV_COLUMNS)}")
        for line_no, raw in enumerate(reader, start=2):
            try:
                effective_from = date.fromisoformat((raw["effective_from"] or "").strip())
                rate = Decimal((raw["annual_rate"] or "").strip())
            except (ValueError, InvalidOperation):
                problems.append(
                    f"line {line_no}: unparseable date or rate "
                    "(dates must be YYYY-MM-DD, rates a fraction like 0.0815)"
                )
                continue
            if not rate.is_finite():
                problems.append(f"line {line_no}: rate must be a finite number")
                continue
            try:
                excess_precision = rate != rate.quantize(Decimal("0.0001"))
            except InvalidOperation:
                excess_precision = True
            if excess_precision:
                problems.append(f"line {line_no}: rate {rate} has more than 4 decimal places")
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

    def diffs(d: date, rate: Decimal, source: str) -> tuple[bool, bool]:
        stored = existing[d]
        return stored.annual_rate != rate, stored.source != source

    conflicts = []
    for d, rate, source in rows:
        if d not in existing:
            continue
        rate_differs, source_differs = diffs(d, rate, source)
        if not rate_differs and not source_differs:
            continue
        stored = existing[d]
        parts = []
        if rate_differs:
            parts.append(f"stored {stored.annual_rate}, file says {rate}")
        if source_differs:
            parts.append(f"stored source {stored.source!r}, file says {source!r}")
        conflicts.append(f"{d}: " + "; ".join(parts))
    if conflicts and not allow_correction:
        raise RateImportError(
            "refusing to overwrite stored rates without --allow-correction: " + "; ".join(conflicts)
        )

    inserted = unchanged = corrected = 0
    corrections: list[str] = []
    for d, rate, source in rows:
        row = existing.get(d)
        if row is None:
            session.add(MclrRate(effective_from=d, annual_rate=rate, source=source))
            inserted += 1
            continue
        rate_differs, source_differs = diffs(d, rate, source)
        if not rate_differs and not source_differs:
            unchanged += 1
            continue
        parts = []
        if rate_differs:
            parts.append(f"rate {row.annual_rate} -> {rate}")
        if source_differs:
            parts.append(f"source {row.source!r} -> {source!r}")
        corrections.append(f"{d}: " + "; ".join(parts))
        row.annual_rate = rate
        row.source = source
        row.recorded_at = utcnow()
        corrected += 1
    session.flush()
    return ImportSummary(
        inserted=inserted,
        unchanged=unchanged,
        corrected=corrected,
        corrections=tuple(corrections),
    )
