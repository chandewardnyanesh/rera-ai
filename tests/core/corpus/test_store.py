from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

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
        session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    finally:
        session.rollback()
        session.close()


def test_replace_corpus_refuses_empty_corpus() -> None:
    session = SessionFactory()
    try:
        with pytest.raises(CorpusValidationError, match="empty corpus"):
            replace_corpus(session, [])
        assert not session.new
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
