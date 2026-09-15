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
    instrument: str = "rules",
) -> CorpusNode:
    return CorpusNode(
        id=node_id,
        effective_from=frm,
        effective_to=to,
        instrument=instrument,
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


def test_child_outliving_parent_is_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="outside parent"):
        validate_corpus(
            [
                _node("P", date(2017, 5, 1), date(2018, 1, 1)),
                _node("P/a", date(2017, 5, 1), parent_id="P"),
            ]
        )


def test_child_covered_by_adjacent_parent_versions_is_valid() -> None:
    validate_corpus(
        [
            _node("P", date(2017, 5, 1), date(2019, 1, 1)),
            _node("P", date(2019, 1, 1), parent_id=None),
            _node("P/a", date(2018, 1, 1), parent_id="P"),
        ]
    )


def test_mixed_instruments_are_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="mixed instruments"):
        validate_corpus(
            [
                _node("R/1", date(2017, 5, 1), date(2019, 1, 1), instrument="act"),
                _node("R/1", date(2019, 1, 1), instrument="rules"),
            ]
        )


def test_self_parent_is_rejected() -> None:
    with pytest.raises(CorpusValidationError, match="is its own parent"):
        validate_corpus([_node("R/1", date(2017, 5, 1), parent_id="R/1")])
