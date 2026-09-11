from datetime import date

from sqlalchemy import Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base


class CorpusNode(Base):
    __tablename__ = "corpus_nodes"

    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    instrument: Mapped[str] = mapped_column(String(32))
    citation_label: Mapped[str] = mapped_column(String(512))
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(64))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("corpus_nodes.id"), nullable=True)
