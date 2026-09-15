import hashlib
from pathlib import Path

import yaml

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.schema import CorpusFile, RawNode, RawVersion
from packages.core.corpus.validation import validate_corpus


def text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _versions(raw: RawNode, spec: CorpusFile) -> list[RawVersion]:
    if raw.versions:
        return raw.versions
    if raw.text is None:  # unreachable: RawNode enforces text xor versions
        raise ValueError(f"node {raw.id!r} has neither text nor versions")
    return [
        RawVersion(
            effective_from=spec.effective_from,
            effective_to=spec.effective_to,
            text=raw.text,
        )
    ]


def _flatten(
    raw: RawNode,
    parent_id: str | None,
    prefix: str,
    spec: CorpusFile,
    out: list[CorpusNode],
) -> None:
    node_id = f"{prefix}/{raw.id}"
    for version in _versions(raw, spec):
        out.append(
            CorpusNode(
                id=node_id,
                effective_from=version.effective_from,
                effective_to=version.effective_to,
                instrument=spec.instrument,
                citation_label=f"{raw.label}, {spec.citation_suffix}",
                text=version.text.strip(),
                text_hash=text_hash(version.text),
                parent_id=parent_id,
            )
        )
    for child in raw.children:
        _flatten(child, node_id, node_id, spec, out)


def load_corpus_file(path: Path) -> list[CorpusNode]:
    spec = CorpusFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    out: list[CorpusNode] = []
    for raw in spec.nodes:
        _flatten(raw, None, spec.id_prefix, spec, out)
    validate_corpus(out)
    return out


def load_corpus_dir(directory: Path) -> list[CorpusNode]:
    nodes: list[CorpusNode] = []
    for path in sorted(directory.glob("*.yaml")):
        nodes.extend(load_corpus_file(path))
    validate_corpus(nodes)
    return nodes
