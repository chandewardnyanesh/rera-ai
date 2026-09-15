import re
from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, Strict, field_validator, model_validator

from packages.core.corpus.models import INSTRUMENTS

_ID_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_]+$")

StrictDate = Annotated[date, Strict()]
StrictOptionalDate = Annotated[date, Strict()] | None


def _validate_id_segment(value: str) -> str:
    if not _ID_SEGMENT_RE.match(value):
        raise ValueError(
            f"id {value!r} must match {_ID_SEGMENT_RE.pattern} (no '/', spaces, or punctuation)"
        )
    return value


def _validate_not_blank(value: str, what: str) -> str:
    if not value.strip():
        raise ValueError(f"{what} must not be blank")
    return value


class RawVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_from: StrictDate
    effective_to: StrictOptionalDate = None
    text: str
    label: str | None = None

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        return _validate_not_blank(value, "version text")

    @field_validator("label")
    @classmethod
    def _label_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _validate_not_blank(value, "version label")


class RawNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    text: str | None = None
    versions: list[RawVersion] = []
    children: list["RawNode"] = []

    @field_validator("id")
    @classmethod
    def _id_is_one_path_segment(cls, value: str) -> str:
        return _validate_id_segment(value)

    @field_validator("label")
    @classmethod
    def _label_not_blank(cls, value: str) -> str:
        return _validate_not_blank(value, "node label")

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _validate_not_blank(value, "node text")

    @model_validator(mode="after")
    def _text_xor_versions(self) -> "RawNode":
        if (self.text is None) == (not self.versions):
            raise ValueError(f"node {self.id!r}: give exactly one of 'text' or 'versions'")
        return self

    @model_validator(mode="after")
    def _unique_child_ids(self) -> "RawNode":
        seen: set[str] = set()
        for child in self.children:
            if child.id in seen:
                raise ValueError(f"node {self.id!r}: duplicate sibling id {child.id!r}")
            seen.add(child.id)
        return self


class CorpusFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: str
    id_prefix: str
    citation_suffix: str
    effective_from: StrictDate
    effective_to: StrictOptionalDate = None
    nodes: list[RawNode] = Field(min_length=1)

    @field_validator("instrument")
    @classmethod
    def _known_instrument(cls, value: str) -> str:
        if value not in INSTRUMENTS:
            raise ValueError(f"unknown instrument {value!r}; expected one of {INSTRUMENTS}")
        return value

    @field_validator("id_prefix")
    @classmethod
    def _id_prefix_is_one_path_segment(cls, value: str) -> str:
        return _validate_id_segment(value)

    @field_validator("citation_suffix")
    @classmethod
    def _citation_suffix_not_blank(cls, value: str) -> str:
        return _validate_not_blank(value, "citation_suffix")

    @model_validator(mode="after")
    def _unique_top_level_ids(self) -> "CorpusFile":
        seen: set[str] = set()
        for node in self.nodes:
            if node.id in seen:
                raise ValueError(f"file {self.id_prefix!r}: duplicate sibling id {node.id!r}")
            seen.add(node.id)
        return self

    @model_validator(mode="after")
    def _versions_within_file_window(self) -> "CorpusFile":
        problems: list[str] = []

        def check(version: RawVersion, node_id: str) -> None:
            outside = version.effective_from < self.effective_from
            if (
                not outside
                and self.effective_to is not None
                and (version.effective_to is None or version.effective_to > self.effective_to)
            ):
                outside = True
            if outside:
                problems.append(
                    f"version [{version.effective_from}, {version.effective_to}) of "
                    f"{node_id!r} is outside file window "
                    f"[{self.effective_from}, {self.effective_to})"
                )

        def walk(node: RawNode) -> None:
            for version in node.versions:
                check(version, node.id)
            for child in node.children:
                walk(child)

        for node in self.nodes:
            walk(node)

        if problems:
            raise ValueError("; ".join(problems))
        return self
