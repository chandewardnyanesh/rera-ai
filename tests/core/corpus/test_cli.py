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


def test_invalid_corpus_exits_non_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path), "--dry-run"]) == 1
    assert "no corpus files" in capsys.readouterr().err


def test_missing_directory_is_a_clean_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path / "missing"), "--dry-run"]) == 1
    assert "not a directory" in capsys.readouterr().err
