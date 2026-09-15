import unicodedata
from datetime import date
from pathlib import Path

import pytest

from packages.core.corpus.loader import load_corpus_dir, load_corpus_file, text_hash
from packages.core.corpus.validation import CorpusValidationError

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
    with pytest.raises(CorpusValidationError, match="exactly one of 'text' or 'versions'"):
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
    with pytest.raises(CorpusValidationError, match="unknown instrument"):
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
    with pytest.raises(CorpusValidationError, match="no '/', spaces, or punctuation"):
        load_corpus_file(path)


def test_misspelled_key_is_rejected(tmp_path: Path) -> None:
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
    versions:
      - effective_from: 2017-05-01
        efective_to: 2019-01-01
        text: "Wording."
""",
    )
    with pytest.raises(CorpusValidationError, match="efective_to"):
        load_corpus_file(path)


def test_duplicate_yaml_key_is_rejected(tmp_path: Path) -> None:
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
    versions:
      - effective_from: 2017-05-01
        effective_to: 2018-01-01
        effective_to: 2019-01-01
        text: "Wording."
""",
    )
    with pytest.raises(CorpusValidationError, match="duplicate key"):
        load_corpus_file(path)


def test_duplicate_sibling_ids_are_rejected(tmp_path: Path) -> None:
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
    versions:
      - effective_from: 2017-05-01
        effective_to: 2018-01-01
        text: "First."
  - id: s1
    label: "Section 1 Again"
    versions:
      - effective_from: 2018-01-01
        text: "Second."
""",
    )
    with pytest.raises(CorpusValidationError, match="duplicate sibling id"):
        load_corpus_file(path)


def test_blank_text_is_rejected(tmp_path: Path) -> None:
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
    text: "   "
""",
    )
    with pytest.raises(CorpusValidationError, match="must not be blank"):
        load_corpus_file(path)


def test_version_outside_file_window_is_rejected(tmp_path: Path) -> None:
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
    versions:
      - effective_from: 1990-01-01
        text: "Old wording."
""",
    )
    with pytest.raises(CorpusValidationError, match="outside file window"):
        load_corpus_file(path)


def test_error_message_names_the_file(tmp_path: Path) -> None:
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
    with pytest.raises(CorpusValidationError) as exc:
        load_corpus_file(path)
    assert str(path) in str(exc.value)


def test_nfc_and_nfd_text_hash_identically() -> None:
    nfc = unicodedata.normalize("NFC", "Café ₹5 ऩ")
    nfd = unicodedata.normalize("NFD", "Café ₹5 ऩ")
    assert text_hash(nfc) == text_hash(nfd)


def test_folded_text_is_stripped_and_hash_matches() -> None:
    nodes = {n.id: n for n in load_corpus_file(FIXTURE)}
    node = nodes["RERA_ACT_2016/s18/1"]
    assert node.text == node.text.strip()
    assert node.text_hash == text_hash(node.text)


def test_version_label_overrides_node_label(tmp_path: Path) -> None:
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
        label: "Rule 18A"
        text: "Renumbered wording."
""",
    )
    rows = sorted(load_corpus_file(path), key=lambda n: n.effective_from)
    assert rows[0].citation_label == "Rule 18, Maharashtra RERA Rules, 2017"
    assert rows[1].citation_label == "Rule 18A, Maharashtra RERA Rules, 2017"


def test_load_corpus_dir_combines_files(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(
        """
instrument: act
id_prefix: A
citation_suffix: "A Act"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording A."
""",
        encoding="utf-8",
    )
    (tmp_path / "b.yml").write_text(
        """
instrument: rules
id_prefix: B
citation_suffix: "B Rules"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording B."
""",
        encoding="utf-8",
    )
    ids = {n.id for n in load_corpus_dir(tmp_path)}
    assert ids == {"A/s1", "B/s1"}


def test_load_corpus_dir_rejects_repeated_prefix(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(
        """
instrument: act
id_prefix: X
citation_suffix: "A Act"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording A."
""",
        encoding="utf-8",
    )
    (tmp_path / "b.yaml").write_text(
        """
instrument: rules
id_prefix: X
citation_suffix: "B Rules"
effective_from: 2017-05-01
nodes:
  - id: s2
    label: "Section 2"
    text: "Wording B."
""",
        encoding="utf-8",
    )
    with pytest.raises(CorpusValidationError, match="id prefix") as exc:
        load_corpus_dir(tmp_path)
    assert "a.yaml" in str(exc.value)
    assert "b.yaml" in str(exc.value)


def test_load_corpus_dir_rejects_empty_directory(tmp_path: Path) -> None:
    with pytest.raises(CorpusValidationError, match="no corpus files"):
        load_corpus_dir(tmp_path)


def test_merge_keys_are_supported(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - <<: &defaults {label: "Section 1"}
    id: s1
    text: "Wording."
""",
    )
    nodes = {n.id: n for n in load_corpus_file(path)}
    assert nodes["X/s1"].citation_label == "Section 1, X Act"


def test_explicit_key_overrides_merged_key(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - <<: &defaults {label: "Default Label"}
    id: s1
    label: "Explicit Label"
    text: "Wording."
""",
    )
    nodes = {n.id: n for n in load_corpus_file(path)}
    assert nodes["X/s1"].citation_label == "Explicit Label, X Act"


def test_empty_node_list_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes: []
""",
    )
    with pytest.raises(CorpusValidationError):
        load_corpus_file(path)


def test_padded_id_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - id: " s1"
    label: "Section 1"
    text: "Wording."
""",
    )
    with pytest.raises(CorpusValidationError, match="must match"):
        load_corpus_file(path)


def test_integer_date_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 1514764800
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording."
""",
    )
    with pytest.raises(CorpusValidationError):
        load_corpus_file(path)


def test_uppercase_extension_is_loaded(tmp_path: Path) -> None:
    (tmp_path / "INSTRUMENT.YAML").write_text(
        """
instrument: act
id_prefix: X
citation_suffix: "X Act"
effective_from: 2017-05-01
nodes:
  - id: s1
    label: "Section 1"
    text: "Wording."
""",
        encoding="utf-8",
    )
    ids = {n.id for n in load_corpus_dir(tmp_path)}
    assert ids == {"X/s1"}
