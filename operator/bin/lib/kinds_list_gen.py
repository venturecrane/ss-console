"""Project the one list of document kinds (operator/contracts/document-kinds.yaml) into Python.

WHY (2026-12-23). The kinds of document the Operator makes were restated in many
places that disagreed: the registry held nineteen and the wording-rules store
ten, so a signing attorney's standing rule about a complaint, an answer or a
medical chronology could not be recorded at all. The store now reads its kinds
from the module this file renders, and the module is rendered from the
registry, so a kind added there is one a rule may name.

The module is a stdlib-only literal with no runtime yaml read: the overlay's
``shared`` package, the jobs runner and the workspace broker (which gets the
overlay's copy in the seat image) each import it in a venv of its own. Every
copy is the same bytes. operator/bin/gen-kinds-list.py writes them; --check
fails when one differs, and operator/bin/tests/test_kinds_list_generation.py
runs it in CI.

The list is never a gate on whether a request runs: a kind it does not hold is
``UNLISTED`` to a caller, said as its own name, never an error.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

GENERATOR = "operator/bin/gen-kinds-list.py"
CONTRACT_REL = "operator/contracts/document-kinds.yaml"
TEST_REL = "operator/bin/tests/test_kinds_list_generation.py"
PYTHON_RELS = (
    "operator/hermes-smd-overlay/shared/kinds_list.py",
    "operator/runners/jobs/jobs/kinds_list.py",
)

_KEY = re.compile(r"\A[a-z][a-z0-9_]{0,39}\Z")
_PRODUCER = re.compile(r"\A[a-z][a-z_]*\Z")
_READER_PATH = re.compile(r"\A[a-z][a-z0-9_/]*\.py\Z")


class ContractError(ValueError):
    """The registry is not a shape this generator renders."""


@dataclass(frozen=True)
class Kinds:
    keys: tuple[str, ...]
    said: dict[str, tuple[str, str]]
    also_said: dict[str, tuple[str, ...]]
    produced_by: dict[str, tuple[str, ...]]
    rules_order: tuple[str, ...]
    rules_read_by: dict[str, tuple[str, ...]]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _said(key: str, raw: Any) -> tuple[str, str]:
    if not isinstance(raw, list) or len(raw) != 2 or not all(isinstance(w, str) and w.strip() == w and w for w in raw):
        raise ContractError(f"{key}.said must be [singular, plural], two plain strings")
    return raw[0], raw[1]


def _also_said(key: str, raw: Any, said: tuple[str, str]) -> tuple[str, ...]:
    """Other words a firm's message names the kind in, beside its ``said`` (``shared/rule_reach.py``)."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw or not all(isinstance(w, str) and w.strip() == w and w for w in raw):
        raise ContractError(f"{key}.also_said must be a non-empty list of plain strings when present")
    if len(set(raw)) != len(raw) or set(raw) & set(said):
        raise ContractError(f"{key}.also_said repeats a word, or one of its said words")
    return tuple(raw)


def _producers(key: str, raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw or not all(isinstance(p, str) and _PRODUCER.match(p) for p in raw):
        raise ContractError(f"{key}.produced_by must be a non-empty list of producer names")
    return tuple(raw)


def _read_by(raw: Any, producers: set[str]) -> dict[str, tuple[str, ...]]:
    if not isinstance(raw, dict):
        raise ContractError("rules_read_by must map each producer to the files that read the firm's rules")
    out: dict[str, tuple[str, ...]] = {}
    for producer, paths in raw.items():
        if not isinstance(paths, list) or not all(isinstance(p, str) and _READER_PATH.match(p) for p in paths):
            raise ContractError(f"rules_read_by.{producer} must be a list of operator/-relative .py paths")
        out[str(producer)] = tuple(paths)
    missing = sorted(producers - set(out))
    if missing:
        raise ContractError(f"rules_read_by names no reader list for {missing}")
    return out


def parse(doc: Any) -> Kinds:
    """The registry's kinds, shape-checked. Raises :class:`ContractError`."""
    if not isinstance(doc, dict) or not isinstance(doc.get("kinds"), list):
        raise ContractError("the registry has no kinds list")
    keys: list[str] = []
    said: dict[str, tuple[str, str]] = {}
    also: dict[str, tuple[str, ...]] = {}
    produced: dict[str, tuple[str, ...]] = {}
    for entry in doc["kinds"]:
        key = entry.get("key") if isinstance(entry, dict) else None
        if not isinstance(key, str) or not _KEY.match(key) or key in said:
            raise ContractError(f"a kind's key is missing, malformed or repeated: {key!r}")
        keys.append(key)
        said[key] = _said(key, entry.get("said"))
        extra = _also_said(key, entry.get("also_said"), said[key])
        if extra:
            also[key] = extra
        produced[key] = _producers(key, entry.get("produced_by"))
    order = doc.get("rules_order")
    if not isinstance(order, list) or sorted(order) != sorted(keys) or len(set(order)) != len(order):
        raise ContractError("rules_order must name every kind exactly once")
    read_by = _read_by(doc.get("rules_read_by"), {p for ps in produced.values() for p in ps})
    return Kinds(tuple(keys), said, also, produced, tuple(order), read_by)


def load(path: Path) -> Kinds:
    return parse(yaml.safe_load(path.read_text(encoding="utf-8")))


def _q(text: str) -> str:
    """A Python string literal in double quotes (the said words carry apostrophes)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _seq(items: tuple[str, ...]) -> str:
    """A tuple literal as ruff formats one on a single line."""
    if len(items) == 1:
        return f"({_q(items[0])},)"
    return "(" + ", ".join(_q(x) for x in items) + ")"


def render(kinds: Kinds) -> str:
    """The module's text: every value a literal, in the registry's order."""
    keys = "".join(f"    {_q(k)},\n" for k in kinds.keys)
    order = "".join(f"    {_q(k)},\n" for k in kinds.rules_order)
    said = "".join(f"    {_q(k)}: ({_q(a)}, {_q(b)}),\n" for k, (a, b) in kinds.said.items())
    also = "".join(f"    {_q(k)}: {_seq(ws)},\n" for k, ws in kinds.also_said.items())
    produced = "".join(f"    {_q(k)}: {_seq(ps)},\n" for k, ps in kinds.produced_by.items())
    read_by = "".join(f"    {_q(p)}: {_seq(xs)},\n" for p, xs in kinds.rules_read_by.items())
    return _TEMPLATE.format(
        generator=GENERATOR,
        contract=CONTRACT_REL,
        test=TEST_REL,
        keys=keys,
        order=order,
        said=said,
        also=also,
        produced=produced,
        read_by=read_by,
    )


def outputs(root: Path) -> dict[Path, str]:
    text = render(load(root / CONTRACT_REL))
    return {root / rel: text for rel in PYTHON_RELS}


_TEMPLATE = '''# GENERATED by {generator} from {contract}.
# DO NOT EDIT BY HAND. Regenerate: python3 {generator}
# CI checks it is in sync ({test}).

"""The one list of document kinds the Operator makes, generated from {contract}.

Stdlib only, no imports: the overlay's ``shared`` package, the jobs runner and
the workspace broker each import their own copy. A kind this list does not hold
is :data:`UNLISTED` to a caller and is said as its own name (:func:`said`): the
list is never a gate on whether a request runs.
"""

from __future__ import annotations

#: Every kind, in the registry's order.
KEYS: tuple[str, ...] = (
{keys})

#: The order the firm's rules name kinds in, a stored rule's kinds and every
#: sentence that says them: the rules store's first ten as it has held them since
#: 2026-11-06, then each kind added since (the registry's ``rules_order``).
RULES_ORDER: tuple[str, ...] = (
{order})

#: How each kind is said to a person, singular and plural.
SAID: dict[str, tuple[str, str]] = {{
{said}}}

#: Other words a firm's message names a kind in, beside how it is said (the
#: registry's ``also_said``): only kinds that have any.
ALSO_SAID: dict[str, tuple[str, ...]] = {{
{also}}}

#: The paths that make each kind today (the registry's ``produced_by``).
PRODUCED_BY: dict[str, tuple[str, ...]] = {{
{produced}}}

#: The files that read the firm's recorded rules for what each producer makes,
#: under operator/; an empty one reads them from its class's installed spec.
RULES_READ_BY: dict[str, tuple[str, ...]] = {{
{read_by}}}

#: What a caller names a kind this list does not hold. A value, never an error.
UNLISTED = "unlisted"


def keys() -> tuple[str, ...]:
    """Every kind, in the registry's order."""
    return KEYS


def is_listed(kind: object) -> bool:
    """True when ``kind`` is one of :data:`KEYS`."""
    return isinstance(kind, str) and kind in SAID


def said(kind: object) -> tuple[str, str]:
    """How ``kind`` is said, singular and plural. An unlisted or unknown kind is its
    name with underscores as spaces, both ways; never raises."""
    if isinstance(kind, str) and kind in SAID:
        return SAID[kind]
    plain = " ".join(str(kind if kind is not None else UNLISTED).replace("_", " ").split())
    return plain, plain


__all__ = [
    "ALSO_SAID",
    "KEYS",
    "PRODUCED_BY",
    "RULES_ORDER",
    "RULES_READ_BY",
    "SAID",
    "UNLISTED",
    "is_listed",
    "keys",
    "said",
]
'''
