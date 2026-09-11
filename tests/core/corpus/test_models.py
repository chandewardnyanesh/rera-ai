import hashlib
from datetime import date

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from packages.core.corpus.models import CorpusNode
from packages.core.db import session_scope

NODE_ID = "TEST_ACT/s1"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _node(text: str, frm: date, to: date | None = None, node_id: str = NODE_ID) -> CorpusNode:
    return CorpusNode(
        id=node_id,
        effective_from=frm,
        effective_to=to,
        instrument="act",
        citation_label="Section 1, Test Act",
        text=text,
        text_hash=_sha(text),
        parent_id=None,
    )


def _cleanup() -> None:
    with session_scope() as session:
        session.execute(
            delete(CorpusNode).where(CorpusNode.id.startswith("TEST_", autoescape=True))
        )


def test_corpus_node_roundtrip() -> None:
    try:
        with session_scope() as session:
            session.add(_node("Original text.", date(2016, 5, 1)))
        with session_scope() as session:
            loaded = session.get(CorpusNode, (NODE_ID, date(2016, 5, 1)))
            assert loaded is not None
            assert loaded.citation_label == "Section 1, Test Act"
            assert loaded.text_hash == _sha("Original text.")
            assert loaded.effective_to is None
    finally:
        _cleanup()


def test_amended_provision_keeps_both_versions() -> None:
    try:
        with session_scope() as session:
            session.add(_node("Original text.", date(2016, 5, 1), date(2019, 1, 1)))
            session.add(_node("Amended text.", date(2019, 1, 1)))
        with session_scope() as session:
            versions = session.scalars(
                select(CorpusNode)
                .where(CorpusNode.id == NODE_ID)
                .order_by(CorpusNode.effective_from)
            ).all()
            assert [v.text for v in versions] == ["Original text.", "Amended text."]
    finally:
        _cleanup()


def test_overlapping_versions_are_rejected_by_the_database() -> None:
    try:
        with (
            pytest.raises(IntegrityError, match="ex_corpus_nodes_no_overlapping_versions"),
            session_scope() as session,
        ):
            session.add(_node("Original text.", date(2016, 5, 1)))
            session.add(_node("Amended text.", date(2019, 1, 1)))
    finally:
        _cleanup()


def test_inverted_validity_window_is_rejected() -> None:
    try:
        with pytest.raises(IntegrityError, match="valid_window"), session_scope() as session:
            session.add(_node("Text.", date(2019, 1, 1), date(2016, 1, 1)))
    finally:
        _cleanup()


def test_malformed_text_hash_is_rejected() -> None:
    try:
        with pytest.raises(IntegrityError, match="text_hash_is_sha256"), session_scope() as session:
            node = _node("Text.", date(2016, 5, 1))
            node.text_hash = "not-a-hash"
            session.add(node)
    finally:
        _cleanup()


def test_unknown_instrument_is_rejected() -> None:
    try:
        with pytest.raises(IntegrityError, match="known_instrument"), session_scope() as session:
            node = _node("Text.", date(2016, 5, 1))
            node.instrument = "blogpost"
            session.add(node)
    finally:
        _cleanup()
