import hashlib
import unicodedata
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from packages.core.corpus.models import CorpusNode
from packages.core.corpus.schema import CorpusFile, RawNode, RawVersion
from packages.core.corpus.validation import CorpusValidationError, validate_corpus


def _construct_mapping_no_duplicates(
    loader: yaml.SafeLoader, node: yaml.Node, deep: bool = False
) -> dict[Any, Any]:
    assert isinstance(node, yaml.MappingNode)
    seen: set[Any] = set()
    for key_node, _ in node.value:
        # Merge keys (`<<: *anchor`) haven't been flattened yet at this point —
        # PyYAML only expands them inside construct_mapping below. Constructing
        # one directly would fail with "could not determine a constructor for
        # the tag 'tag:yaml.org,2002:merge'", so skip the duplicate check for
        # it and let construct_mapping merge it in as usual.
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        try:
            is_duplicate = key in seen
        except TypeError:
            # Unhashable key (e.g. a list or dict used as a key): let
            # construct_mapping raise PyYAML's own ConstructorError for it.
            continue
        if is_duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"duplicate key: {key!r}",
                key_node.start_mark,
            )
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of silently overwriting."""


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping_no_duplicates
)


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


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
        label = version.label if version.label is not None else raw.label
        normalized = normalize_text(version.text)
        out.append(
            CorpusNode(
                id=node_id,
                effective_from=version.effective_from,
                effective_to=version.effective_to,
                instrument=spec.instrument,
                citation_label=normalize_text(f"{label}, {spec.citation_suffix}"),
                text=normalized,
                text_hash=text_hash(normalized),
                parent_id=parent_id,
            )
        )
    for child in raw.children:
        _flatten(child, node_id, node_id, spec, out)


def _parse_yaml(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        return yaml.load(text, Loader=_StrictLoader)
    except yaml.YAMLError as err:
        raise CorpusValidationError(f"{path}: {err}") from err


def _load_spec(path: Path) -> CorpusFile:
    data = _parse_yaml(path)
    try:
        return CorpusFile.model_validate(data)
    except PydanticValidationError as err:
        raise CorpusValidationError(f"{path}: {err}") from err


def _load_and_flatten(path: Path) -> tuple[CorpusFile, list[CorpusNode]]:
    spec = _load_spec(path)
    out: list[CorpusNode] = []
    for raw in spec.nodes:
        _flatten(raw, None, spec.id_prefix, spec, out)
    try:
        validate_corpus(out)
    except CorpusValidationError as err:
        raise CorpusValidationError(f"{path}: {err}") from err
    return spec, out


def load_corpus_file(path: Path) -> list[CorpusNode]:
    _, nodes = _load_and_flatten(path)
    return nodes


def load_corpus_dir(directory: Path) -> list[CorpusNode]:
    if not directory.is_dir():
        raise CorpusValidationError(f"{directory}: not a directory")
    paths = sorted(
        {p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")},
        key=lambda p: p.name,
    )
    if not paths:
        raise CorpusValidationError(f"{directory}: no corpus files (*.yaml or *.yml) found")

    nodes: list[CorpusNode] = []
    prefix_sources: dict[str, str] = {}
    for path in paths:
        spec, file_nodes = _load_and_flatten(path)
        if spec.id_prefix in prefix_sources:
            raise CorpusValidationError(
                f"id prefix {spec.id_prefix!r} used by both "
                f"{prefix_sources[spec.id_prefix]} and {path.name}"
            )
        prefix_sources[spec.id_prefix] = path.name
        nodes.extend(file_nodes)

    validate_corpus(nodes)
    return nodes
