from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from packages.core.corpus.models import CorpusNode


class CitationResolutionError(Exception):
    """A citation cannot be resolved. Drafting must never catch this and continue."""


@dataclass(frozen=True, slots=True)
class ProvisionVersion:
    """Immutable snapshot of one corpus version, taken when the resolver is built."""

    id: str
    effective_from: date
    effective_to: date | None
    instrument: str
    citation_label: str
    text: str
    text_hash: str


def _window(version: ProvisionVersion) -> str:
    end = version.effective_to.isoformat() if version.effective_to else "open"
    return f"[{version.effective_from.isoformat()}, {end})"


class InMemoryCitationResolver:
    def __init__(self, nodes: Iterable[CorpusNode]) -> None:
        grouped: dict[str, list[ProvisionVersion]] = {}
        for node in nodes:
            # Read each attribute once, at construction time, so a later mutation
            # of the source node (or a detached ORM session) cannot change what
            # this resolver returns.
            version = ProvisionVersion(
                id=node.id,
                effective_from=node.effective_from,
                effective_to=node.effective_to,
                instrument=node.instrument,
                citation_label=node.citation_label,
                text=node.text,
                text_hash=node.text_hash,
            )
            grouped.setdefault(version.id, []).append(version)

        problems: list[str] = []
        versions: dict[str, tuple[ProvisionVersion, ...]] = {}
        for node_id, group in grouped.items():
            for version in group:
                if (
                    version.effective_to is not None
                    and version.effective_to <= version.effective_from
                ):
                    problems.append(f"{node_id}: empty or inverted window {_window(version)}")

            ordered = sorted(group, key=lambda v: v.effective_from)
            for earlier, later in pairwise(ordered):
                if earlier.effective_from == later.effective_from:
                    problems.append(
                        f"{node_id}: duplicate version from {later.effective_from.isoformat()}"
                    )
                elif earlier.effective_to is None or earlier.effective_to > later.effective_from:
                    problems.append(
                        f"{node_id}: overlapping versions from "
                        f"{earlier.effective_from.isoformat()} and "
                        f"{later.effective_from.isoformat()}"
                    )
            versions[node_id] = tuple(ordered)

        if problems:
            raise CitationResolutionError("; ".join(sorted(set(problems))))

        self._versions = versions

    def version_in_force(self, node_id: str, *, as_of: date) -> ProvisionVersion:
        if type(as_of) is not date:
            raise TypeError(f"as_of must be a datetime.date, got {type(as_of).__name__}")
        versions = self._versions.get(node_id)
        if not versions:
            raise CitationResolutionError(
                f"unknown corpus node: {node_id} (check the id for typos, or reload the corpus)"
            )
        for version in versions:
            starts = version.effective_from <= as_of
            not_ended = version.effective_to is None or as_of < version.effective_to
            if starts and not_ended:
                return version
        windows = ", ".join(_window(v) for v in versions)
        raise CitationResolutionError(
            f"{node_id} not in force on {as_of.isoformat()} (versions: {windows})"
        )

    def resolve(self, node_id: str, *, as_of: date) -> str:
        return self.version_in_force(node_id, as_of=as_of).citation_label

    def resolve_all(self, node_ids: Sequence[str], *, as_of: date) -> list[str]:
        if isinstance(node_ids, str):
            raise TypeError("node_ids must be a sequence of ids, not a single string")
        labels: list[str] = []
        failures: list[str] = []
        seen_failures: set[str] = set()
        for node_id in node_ids:
            try:
                labels.append(self.resolve(node_id, as_of=as_of))
            except CitationResolutionError as err:
                message = str(err)
                if message not in seen_failures:
                    seen_failures.add(message)
                    failures.append(message)
        if failures:
            raise CitationResolutionError("; ".join(failures))
        return labels
