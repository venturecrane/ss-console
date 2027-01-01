"""Which seat this is, and the seat's customer.yaml as parsed YAML: one reader.

Every process on a seat (the gateway, the broker, the task runner, each
connector, each skill's pre_run.py, the operator tools) used to read the seat
slug from the environment and parse customer.yaml with its own copy of the same
two lines. This module is the one home for both; each process carries a
byte-identical copy, stamped by operator/bin/gen-skill-shared.py from
operator/contracts/skill-shared-modules.yaml. Edit this file (the source), then
run the generator; never edit a copy.

What a missing value does is the CALLER's choice, named at every call:
``on_missing`` has no default, so a reader that falls open on an unset slug or
an absent file says so in its own text. Every call site's behaviour is pinned by
operator/contracts/seat-config-callers.json, which runs each one over fixed
inputs.

A customer.yaml may name a client's settings in the Product Definition's words
or in the older ones the programs read (operator/contracts/
client-settings-names.yaml is the one table). :func:`parse` and :func:`load`
hand back the older words whichever the file uses, so no reader spells both.

Stdlib only at import time: PyYAML is imported when a document is parsed, so a
process that only asks which seat it is never needs it.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Literal, NamedTuple, overload

logger = logging.getLogger(__name__)

#: The environment variable every seat process reads to learn which seat it is.
SLUG_VAR = "CUSTOMER_SLUG"
#: The name the gateway's plugins receive the slug under (the agent's own process).
ALT_SLUG_VAR = "SMD_CUSTOMER_SLUG"
#: The variable naming where this process reads the seat's customer.yaml.
FILE_VAR = "SMD_CUSTOMER_YAML_PATH"

#: ``on_missing`` for :func:`slug`: what an UNSET variable reads as.
#:   raise   KeyError, as ``os.environ[name]``
#:   none    None, as ``os.environ.get(name)``
#:   empty   "", as ``os.environ.get(name, "")``
SLUG_MISSING = ("raise", "none", "empty")
#: ``alternate`` for :func:`slug`: whether ``SMD_CUSTOMER_SLUG`` is consulted.
#:   none    never
#:   first   ``SMD_CUSTOMER_SLUG or <slug>``
#:   after   ``<slug> or SMD_CUSTOMER_SLUG``
SLUG_ALTERNATE = ("none", "first", "after")
#: ``on_missing`` for :func:`load`: what an ABSENT file (FileNotFoundError) reads as.
#:   raise   FileNotFoundError propagates
#:   none    None
#:   empty   {}
FILE_MISSING = ("raise", "none", "empty")

#: The version of the settings-name table below. An image and a tasks bundle each
#: declare it, so a release that cannot read the new words is told apart.
SETTINGS_NAMES = 2
#: (where, new word, old word): the contract's ``keys``. Embedded because no seat
#: process can read the contract; a test pins the two together.
SETTING_KEYS: tuple[tuple[str, str, str], ...] = (
    ("personas[]", "permissions", "entitlements"),
    ("personas[].entitlements", "set", "exposure"),
    ("personas[].entitlements", "limit", "exposure_ceiling"),
    ("people[]", "communication_channel", "channel"),
    ("personas[].skills[].settings", "per_task_cap_usd", "per_job_cap_usd"),
    ("machine", "work_memory_mb", "lane_memory_mb"),
)
#: The permission scale's stored values, the least strict first (the contract's ``scale``).
LEVELS = ("autonomous", "confirm", "draft_for_review", "refused")
#: The kind of action that saves into the client's own systems, and the levels it has: done, or not done.
SAVING = "internal_write"
SAVING_LEVELS = ("autonomous", "refused")
_LEVEL_WORDS = {
    "handles_it": "autonomous",
    "asks_first": "confirm",
    "prepares_it": "draft_for_review",
}
#: (where, every value of the mapping there, {new word: old word}): its ``values``.
SETTING_VALUES: tuple[tuple[str, bool, dict[str, str]], ...] = (
    ("personas[].entitlements.exposure", True, _LEVEL_WORDS),
    ("personas[].entitlements.exposure_ceiling", True, _LEVEL_WORDS),
    ("users[].role", False, {"administrator": "principal"}),
)
#: {kind of action: {a level it no longer has: the level that is read as}}: its ``older_levels``. A save the settings
#: said to prepare was always made at once.
OLDER_LEVELS = {SAVING: {"draft_for_review": "autonomous"}}


def changed_level(action_class: str, stored: Any) -> str | None:
    """The level a client's own change, as the seat stored it, stands for; None when it is no level.
    An older level is read as it is in the settings, and the caller holds it at the agreed limit like any other."""
    if stored not in LEVELS:
        return None
    return OLDER_LEVELS.get(action_class, {}).get(stored, stored)


class _Rule:
    """What the table says about one place in the document."""

    def __init__(self) -> None:
        self.keys: dict[str, str] = {}  # new word -> old, for a mapping here
        self.words: dict[str, str] = {}  # new word -> old, for a value here
        self.older: dict[str, str] = {}  # a level no longer had here -> what it is read as
        self.under: dict[str, _Rule] = {}  # by the key's old word
        self.each: _Rule | None = None  # every value of a mapping here
        self.item: _Rule | None = None  # every item of a list here


def _rules() -> _Rule:
    root = _Rule()

    def at(where: str) -> _Rule:
        rule = root
        for step in where.split("."):
            name = step.removesuffix("[]")
            rule = rule.under.setdefault(name, _Rule())
            if name != step:
                rule.item = rule = rule.item or _Rule()
        return rule

    for where, new, old in SETTING_KEYS:
        at(where).keys[new] = old
    for where, each, words in SETTING_VALUES:
        rule = at(where)
        if each:
            rule.each = _Rule()
            for kind, older in OLDER_LEVELS.items():
                own = at(f"{where}.{kind}")
                own.words, own.older = words, older
            rule = rule.each
        rule.words = words
    return root


_RULES = _rules()


class _Both(NamedTuple):
    """One setting a document carries under both words."""

    new: str
    old: str
    differs: bool


class _Seen:
    """What one translation met."""

    def __init__(self) -> None:
        self.renamed = False
        self.both: list[_Both] = []


def _differs(one: Any, other: Any) -> bool:
    try:
        return bool(one != other)
    except RecursionError:  # a YAML alias may make a value hold itself
        return True


def _translate(value: Any, rule: _Rule | None, where: str, seen: _Seen) -> Any:
    """``value`` in the old words; ``value`` itself when nothing in it changes."""
    if rule is None:
        return value
    if isinstance(value, dict):
        return _translate_mapping(value, rule, where, seen)
    if isinstance(value, list):
        items = [_translate(v, rule.item, f"{where}[{i}]", seen) for i, v in enumerate(value)]
        return items if any(a is not b for a, b in zip(items, value, strict=True)) else value
    if isinstance(value, str):
        if value in rule.words:
            seen.renamed = True
            value = rule.words[value]
        return rule.older.get(value, value)
    return value


def _translate_mapping(value: dict[Any, Any], rule: _Rule, where: str, seen: _Seen) -> Any:
    out: dict[Any, Any] = {}
    dropped: list[tuple[str, str, Any]] = []
    changed = False
    prefix = f"{where}." if where else ""
    for key, item in value.items():
        name: Any = rule.keys.get(key, key)
        done = _translate(item, rule.under.get(name, rule.each), f"{prefix}{key}", seen)
        if name != key:
            seen.renamed = changed = True
            if name in value:
                dropped.append((key, name, done))
                continue
        changed = changed or done is not item
        out[name] = done
    for key, name, done in dropped:
        both = _Both(f"{prefix}{key}", f"{prefix}{name}", _differs(done, out[name]))
        seen.both.append(both)
    return out if changed else value


def _primary(on_missing: str) -> str | None:
    if on_missing == "raise":
        return os.environ[SLUG_VAR]
    if on_missing == "none":
        return os.environ.get(SLUG_VAR)
    if on_missing == "empty":
        return os.environ.get(SLUG_VAR, "")
    raise ValueError(f"on_missing must be one of {SLUG_MISSING}, not {on_missing!r}")


@overload
def slug(
    *,
    on_missing: Literal["raise", "empty"],
    alternate: Literal["none", "first"] = "none",
) -> str: ...
@overload
def slug(*, on_missing: str, alternate: str = "none") -> str | None: ...
def slug(*, on_missing: str, alternate: str = "none") -> str | None:
    """This seat's slug from the environment, exactly as read (no stripping).

    ``on_missing`` names what an unset variable reads as (:data:`SLUG_MISSING`);
    ``alternate`` names whether, and in which order, ``SMD_CUSTOMER_SLUG`` is
    consulted (:data:`SLUG_ALTERNATE`). Each is evaluated left to right with
    Python's ``or``, so an empty value falls through to the next exactly as the
    expression it replaces did.
    """
    if alternate == "none":
        return _primary(on_missing)
    if alternate == "first":
        return os.environ.get(ALT_SLUG_VAR) or _primary(on_missing)
    if alternate == "after":
        return _primary(on_missing) or os.environ.get(ALT_SLUG_VAR)
    raise ValueError(f"alternate must be one of {SLUG_ALTERNATE}, not {alternate!r}")


def persona() -> str:
    """The persona this process runs as, from the environment (Hermes' own name first), or "" when none is named."""
    return os.environ.get("HERMES_ACTIVE_PROFILE") or os.environ.get("SMD_ACTIVE_PERSONA") or ""


def canonical(doc: Any) -> Any:
    """``doc`` (a parsed customer.yaml) with each setting under its old word.

    Only the table's own places are touched; everything else, of whatever shape,
    comes back as it was. A new object, and ``doc`` is never changed. Where both
    words are carried the old one stands (:func:`name_conflicts`).
    """
    out = _translate(doc, _RULES, "", _Seen())
    return dict(doc) if out is doc and isinstance(doc, dict) else out


def name_conflicts(doc: Any) -> list[tuple[str, str]]:
    """(new, old) paths, as written in the file, of every setting carried under
    both words. A validator refuses these; their values are never returned."""
    seen = _Seen()
    _translate(doc, _RULES, "", seen)
    return [(both.new, both.old) for both in seen.both]


def uses_new_names(doc: Any) -> bool:
    """Whether any setting in ``doc`` is written in a new word. ``doc`` is the
    parsed document or its YAML as text or bytes, which raises what :func:`parse` raises."""
    if isinstance(doc, str | bytes):
        import yaml

        doc = yaml.safe_load(doc)
    seen = _Seen()
    _translate(doc, _RULES, "", seen)
    return seen.renamed


def parse(source: Any) -> Any:
    """A YAML document (text, bytes or an open stream) parsed safely; what
    ``yaml.safe_load`` returns or raises, its settings in the old words."""
    import yaml

    # The C loader where PyYAML has it: the same document, many times faster.
    doc = yaml.load(source, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    seen = _Seen()
    out = _translate(doc, _RULES, "", seen)
    differ = [f"{both.new} and {both.old}" for both in seen.both if both.differs]
    if differ:
        logger.warning(
            "customer.yaml carries both words for a setting and they differ; the old word is used: %s",
            "; ".join(differ),
        )
    return out


def load(path: str | os.PathLike[str], *, encoding: str | None, on_missing: str) -> Any:
    """The YAML document at ``path`` (customer.yaml, or a file beside it), parsed.

    ``encoding`` is passed to the read as given (None is the locale's, as
    ``Path.read_text()`` with no argument). ``on_missing`` names what an absent
    file reads as (:data:`FILE_MISSING`); every other failure (a directory, a
    permission error, bytes that do not decode, YAML that does not parse)
    propagates as the exception the read or the parse raised.
    """
    if on_missing not in FILE_MISSING:
        raise ValueError(f"on_missing must be one of {FILE_MISSING}, not {on_missing!r}")
    try:
        text = Path(path).read_text(encoding=encoding)
    except FileNotFoundError:
        if on_missing == "raise":
            raise
        return None if on_missing == "none" else {}
    return parse(text)


__all__ = [
    "ALT_SLUG_VAR",
    "FILE_VAR",
    "LEVELS",
    "OLDER_LEVELS",
    "SAVING",
    "SAVING_LEVELS",
    "SETTINGS_NAMES",
    "SETTING_KEYS",
    "SETTING_VALUES",
    "SLUG_VAR",
    "canonical",
    "changed_level",
    "load",
    "name_conflicts",
    "parse",
    "persona",
    "slug",
    "uses_new_names",
]
