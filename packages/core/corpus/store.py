from collections.abc import Iterable

from sqlalchemy import delete
from sqlalchemy.orm import Session

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.validation import CorpusValidationError, validate_corpus


def replace_corpus(session: Session, nodes: Iterable[CorpusNode]) -> int:
    """Replace the stored corpus with `nodes` in the caller's transaction.

    Validates first, so an inconsistent corpus never reaches the database.
    The caller owns the transaction: commit to publish, roll back to discard.
    """
    rows = list(nodes)
    if not rows:
        raise CorpusValidationError("refusing to replace the corpus with an empty corpus")
    validate_corpus(rows)
    session.execute(delete(CorpusNode))
    session.add_all(rows)
    session.flush()
    return len(rows)
