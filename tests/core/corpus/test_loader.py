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
