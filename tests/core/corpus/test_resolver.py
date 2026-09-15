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
