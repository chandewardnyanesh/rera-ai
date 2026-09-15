from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from itertools import pairwise

from packages.core.corpus.models import CorpusNode


class CorpusValidationError(ValueError):
    """The corpus is internally inconsistent. Never load a partial corpus."""


def _merge_windows(versions: list[CorpusNode]) -> list[tuple[date, date | None]]:
    """Merge a sorted-by-start set of versions into contiguous coverage windows."""
    ordered = sorted(versions, key=lambda v: v.effective_from)
    merged: list[tuple[date, date | None]] = []
    for version in ordered:
        if merged and merged[-1][1] == version.effective_from:
            start, _ = merged[-1]
            merged[-1] = (start, version.effective_to)
        else:
            merged.append((version.effective_from, version.effective_to))
    return merged


def _covered(windows: list[tuple[date, date | None]], frm: date, to: date | None) -> bool:
    for start, end in windows:
        if start <= frm and (end is None or (to is not None and to <= end)):
            return True
    return False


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

        instruments = {v.instrument for v in versions}
        if len(instruments) > 1:
            problems.append(f"{node_id}: mixed instruments {sorted(instruments)}")

    for node in nodes:
        if node.parent_id is None:
            continue
        if node.parent_id == node.id:
            problems.append(f"{node.id}: is its own parent")
            continue
        if node.parent_id not in versions_by_id:
            problems.append(f"{node.id}: parent {node.parent_id} not in corpus")
            continue
        parent_windows = _merge_windows(versions_by_id[node.parent_id])
        if not _covered(parent_windows, node.effective_from, node.effective_to):
            problems.append(
                f"{node.id}: window [{node.effective_from}, {node.effective_to}) outside "
                f"parent {node.parent_id} coverage "
                f"(a plain 'text:' node is in force for the whole file window; "
                f"use 'versions:' to give it a narrower window)"
            )

    if problems:
        raise CorpusValidationError("; ".join(sorted(set(problems))))
