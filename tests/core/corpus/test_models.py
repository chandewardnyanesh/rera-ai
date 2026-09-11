from datetime import date

from packages.core.corpus.models import CorpusNode
from packages.core.db import session_scope

NODE_ID = "TEST_ACT/s1"


def test_corpus_node_roundtrip() -> None:
    node = CorpusNode(
        id=NODE_ID,
        instrument="act",
        citation_label="Section 1, Test Act",
        text="This is section one.",
        text_hash="abc123",
        effective_from=date(2016, 5, 1),
        effective_to=None,
        parent_id=None,
    )
    try:
        with session_scope() as session:
            session.merge(node)

        with session_scope() as session:
            loaded = session.get(CorpusNode, NODE_ID)
            assert loaded is not None
            assert loaded.citation_label == "Section 1, Test Act"
            assert loaded.effective_from == date(2016, 5, 1)
            assert loaded.effective_to is None
    finally:
        with session_scope() as session:
            leftover = session.get(CorpusNode, NODE_ID)
            if leftover is not None:
                session.delete(leftover)
