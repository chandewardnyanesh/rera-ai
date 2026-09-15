from collections import defaultdict
from collections.abc import Sequence
from itertools import pairwise

from packages.core.corpus.models import CorpusNode


class CorpusValidationError(ValueError):
    """The corpus is internally inconsistent. Never load a partial corpus."""


def validate_corpus(nodes: Sequence[CorpusNode]) -> None:
    """Check every invariant and report all violations together."""
    problems: list[str] = []
    versions_by_id: dict[str, list[CorpusNode]] = defaultdict(list)
    for node in nodes:
        versions_by_id[node.id].append(node)
        if node.effective_to is not None and node.effective_to <= node.effective_from:
            problems.append(
                f"{node.id}: empty or inverted window [{node.effective_from}, {node.effective_to})"
            )

    for node_id, versions in versions_by_id.items():
        ordered = sorted(versions, key=lambda v: v.effective_from)
        for earlier, later in pairwise(ordered):
            if earlier.effective_from == later.effective_from:
                problems.append(f"{node_id}: duplicate version from {later.effective_from}")
            elif earlier.effective_to is None or earlier.effective_to > later.effective_from:
                problems.append(
                    f"{node_id}: version from {earlier.effective_from} overlaps "
                    f"version from {later.effective_from}"
                )

    for node in nodes:
        if node.parent_id is not None and node.parent_id not in versions_by_id:
            problems.append(f"{node.id}: parent {node.parent_id} not in corpus")

    if problems:
        raise CorpusValidationError("; ".join(sorted(set(problems))))
