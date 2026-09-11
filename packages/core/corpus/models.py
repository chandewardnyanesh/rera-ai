from datetime import date

from sqlalchemy import CheckConstraint, Date, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base

INSTRUMENTS = ("act", "rules", "regulations", "circular")


class CorpusNode(Base):
    """One version of one statutory provision.

    A provision amended by text substitution gets a new row with the same `id`
    and a later `effective_from`; the previous row's `effective_to` is set to the
    amendment date. Versions of one `id` may never overlap — enforced in the
    database by the `ex_corpus_nodes_no_overlapping_versions` EXCLUDE constraint,
    created in migration `0001` (deferred, so a loader can insert an amended
    version and close out the old one in either order within one transaction).
    Alembic autogenerate does not compare EXCLUDE constraints, so this constraint
    is not declared here; the overlap test in `tests/core/corpus/test_models.py`
    is its guard.

    `parent_id` names the parent provision's `id`. It is not a foreign key
    because `id` alone is not unique; the corpus loader validates it.
    """

    __tablename__ = "corpus_nodes"
    __table_args__ = (
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from", name="valid_window"
        ),
        CheckConstraint("text_hash ~ '^[0-9a-f]{64}$'", name="text_hash_is_sha256"),
        CheckConstraint(
            "instrument IN (" + ", ".join(f"'{i}'" for i in INSTRUMENTS) + ")",
            name="known_instrument",
        ),
        Index("ix_corpus_nodes_parent_id", "parent_id"),
    )

    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, primary_key=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    instrument: Mapped[str] = mapped_column(String(32))
    citation_label: Mapped[str] = mapped_column(String(512))
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    parent_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
