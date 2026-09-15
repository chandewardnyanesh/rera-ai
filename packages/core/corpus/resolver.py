from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date

from packages.core.corpus.models import CorpusNode


class CitationResolutionError(Exception):
    """A citation cannot be resolved. Drafting must never catch this and continue."""


def _window(node: CorpusNode) -> str:
    end = node.effective_to.isoformat() if node.effective_to else "open"
    return f"[{node.effective_from.isoformat()}, {end})"


class InMemoryCitationResolver:
    def __init__(self, nodes: Iterable[CorpusNode]) -> None:
        grouped: dict[str, list[CorpusNode]] = defaultdict(list)
        for node in nodes:
            grouped[node.id].append(node)
        self._versions = {
            node_id: sorted(versions, key=lambda v: v.effective_from)
            for node_id, versions in grouped.items()
        }

    def version_in_force(self, node_id: str, *, as_of: date) -> CorpusNode:
        versions = self._versions.get(node_id)
        if not versions:
            raise CitationResolutionError(f"unknown corpus node: {node_id}")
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
        labels: list[str] = []
        failures: list[str] = []
        for node_id in node_ids:
            try:
                labels.append(self.resolve(node_id, as_of=as_of))
            except CitationResolutionError as err:
                failures.append(str(err))
        if failures:
            raise CitationResolutionError("; ".join(failures))
        return labels
