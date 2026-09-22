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


def test_excess_precision_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1997-01-01,0.089955,src\n")
    with pytest.raises(RateImportError, match="more than 4 decimal places"):
        read_rates_csv(path)


def test_excel_utf8_bom_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "rates.csv"
    path.write_text("﻿" + HEADER + "1997-01-01,0.0900,src\n", encoding="utf-8")
    rows = read_rates_csv(path)
    assert len(rows) == 1


def test_unparseable_date_hints_at_the_format(tmp_path: Path) -> None:
    path = _write(tmp_path, "10/01/2020,0.0815,src\n")
    with pytest.raises(RateImportError, match="YYYY-MM-DD"):
        read_rates_csv(path)


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(RateImportError, match="no rates"):
        read_rates_csv(_write(tmp_path, ""))


def test_missing_file_is_refused_cleanly(tmp_path: Path) -> None:
    with pytest.raises(RateImportError):
        read_rates_csv(tmp_path / "does-not-exist.csv")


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


def test_source_only_change_is_refused_without_flag(db_session: Session, tmp_path: Path) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    changed = read_rates_csv(_write(tmp_path, "1997-04-01,0.0950,revised citation\n"))
    with pytest.raises(RateImportError, match="allow-correction"):
        import_rates(db_session, changed)
    stored = db_session.get(MclrRate, date(1997, 4, 1))
    assert stored is not None
    assert stored.source == "SYNTHETIC TEST DATA - not a real SBI rate"


def test_source_only_change_is_applied_with_flag(db_session: Session, tmp_path: Path) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    changed = read_rates_csv(_write(tmp_path, "1997-04-01,0.0950,revised citation\n"))
    summary = import_rates(db_session, changed, allow_correction=True)
    stored = db_session.get(MclrRate, date(1997, 4, 1))
    assert stored is not None
    assert stored.source == "revised citation"
    assert summary.corrected == 1
    assert summary.corrections == (
        "1997-04-01: source 'SYNTHETIC TEST DATA - not a real SBI rate' -> 'revised citation'",
    )


def test_rate_correction_is_described(db_session: Session, tmp_path: Path) -> None:
    import_rates(db_session, read_rates_csv(SYNTHETIC))
    changed = read_rates_csv(
        _write(tmp_path, "1997-04-01,0.0975,SYNTHETIC TEST DATA - not a real SBI rate\n")
    )
    summary = import_rates(db_session, changed, allow_correction=True)
    assert summary.corrections == ("1997-04-01: rate 0.0950 -> 0.0975",)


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


def test_cli_reports_coverage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["import-mclr", str(SYNTHETIC), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "history covers" in out
    assert "1997-01-01" in out
