from datetime import date

from pydantic import BaseModel, field_validator, model_validator

from packages.core.corpus.models import INSTRUMENTS


class RawVersion(BaseModel):
    effective_from: date
    effective_to: date | None = None
    text: str


class RawNode(BaseModel):
    id: str
    label: str
    text: str | None = None
    versions: list[RawVersion] = []
    children: list["RawNode"] = []

    @field_validator("id")
    @classmethod
    def _id_is_one_path_segment(cls, value: str) -> str:
        if not value or "/" in value:
            raise ValueError(f"node id {value!r} must be non-empty and must not contain '/'")
        return value

    @model_validator(mode="after")
    def _text_xor_versions(self) -> "RawNode":
        if (self.text is None) == (not self.versions):
            raise ValueError(f"node {self.id!r}: give exactly one of 'text' or 'versions'")
        return self


class CorpusFile(BaseModel):
    instrument: str
    id_prefix: str
    citation_suffix: str
    effective_from: date
    effective_to: date | None = None
    nodes: list[RawNode]

    @field_validator("instrument")
    @classmethod
    def _known_instrument(cls, value: str) -> str:
        if value not in INSTRUMENTS:
            raise ValueError(f"unknown instrument {value!r}; expected one of {INSTRUMENTS}")
        return value
