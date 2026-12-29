"""The one reader of an installed ``wording.json``: the install letter and the job lanes ask here.

WHY (2026-11-06). A firm's confirmed wording rule ("never cite the medical
records in a brief") was installed into ``specs/classes/work_product/*.md`` and
read only by chat turns. Every document a firm actually receives is made by a
queued job, and no job read the rule, so the firm was told "recorded, but not yet
in effect" and SMD pasted rules into prompt files by hand. The seat's spec
applier now writes each confirmed ``work_product`` rule, with the document kinds
and the attorney it covers, to ``classes/work_product/wording.json`` beside
``layout.json``, under the same root-computed manifest. The drafting and demand
lanes read it here and put the rules in scope into what they send the model; the
install letter reads it here to say whether the rule is in effect.

THE FILE EXISTS TWICE, byte for byte, because the seat runs the overlay and the
jobs runner in different venvs and neither imports the other:
``operator/hermes-smd-overlay/shared/wording_rules_store.py`` and
``operator/runners/tasks/tasks/wording_rules_store.py``.
``tests/test_wording_rules_store_parity.py`` (both sides) fails if they differ.

THREE ANSWERS, the layout store's: ``NONE`` is a seat with no wording rules,
``OK`` is a file its manifest vouches for, ``UNUSABLE`` is a store that is
present and cannot be trusted, which is never read as "no rules".

WHICH RULES A DOCUMENT GETS is decided here, in code, by the document's kind and
the attorney whose name it goes out under (:func:`applicable`). A rule for
another kind or another attorney is never selected.

A KIND THIS RELEASE DOES NOT KNOW (2026-12-23). The image and the jobs bundle
are released apart and either can be rolled back, so a reader can meet a file a
newer writer made. A rule whose ``doc_kinds`` names a well-formed kind outside
:data:`KINDS` is kept and selected by no document this release makes for
that kind, and it is said as its name (:func:`kind_words`). Only a malformed
kind makes the file a problem, because one stored rule must never stop every
job. What may be RECORDED is
unchanged: the writers still accept only :data:`KINDS`, or :data:`AS_SAID`.

A RULE KEPT AS IT WAS SAID (2026-12-29). A person may state a rule for documents
none of :data:`KINDS` names. It is recorded for :data:`AS_SAID` with ``scope``,
plain words for which documents it covers. No code compares a scope with a
document: whoever makes or checks one is shown the rule and the words, and
judges. So :func:`applicable` never selects such a rule for a kind. A rule for
:data:`AS_SAID` with no scope is still read.

STDLIB ONLY: both venvs and both test suites load it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The schema of ``wording.json``. Bumped with the applier's renderer.
SCHEMA_VERSION = 1
#: The output class whose rules shape a filed document (ADR 0083).
RULE_CLASS = "work_product"
WORDING_NAME = "wording.json"
WORDING_REL = f"classes/{RULE_CLASS}/{WORDING_NAME}"
MANIFEST = "manifest.json"
#: The manifest's section naming this file and its digest.
MANIFEST_KEY = "wordings"

#: Every kind of document a wording rule may cover. The drafting lane's seven
#: (``plugins/hermes-smd-lanes/drafting.py`` ``DOCUMENT_CLASSES``), the demand
#: lane's one, and the two a chat turn makes: the plain letter, and the client's
#: settlement statement (the settlement-statement-feeder skill, 2026-11-25).
KINDS: tuple[str, ...] = (
    "mediation_brief",
    "discovery_set",
    "discovery_response",
    "memo",
    "depo_outline",
    "pleadings_chart",
    "osc_response",
    "demand_letter",
    "letter",
    "settlement_statement",
)

#: The shape of a document kind's name: lowercase letters, digits and
#: underscores, starting with a letter. A stored kind of this shape outside
#: :data:`KINDS` is one a later release knows; any other shape is a broken file.
KIND_SLUG = re.compile(r"\A[a-z][a-z0-9_]{0,39}\Z")

#: What a rule is recorded for when its documents are said in the ``scope``'s own
#: words, not by a kind of :data:`KINDS`: never in it, and never beside one.
AS_SAID = "as_said"
#: The longest scope, on one line.
SCOPE_MAX = 80

#: The kinds only a chat turn makes. No queued job makes them, so none reads
#: this file for them: a chat turn reads the rule from its class's installed
#: spec (``classes/work_product/<property>.md``, where the applier renders every
#: confirmed rule of the class).
CHAT_KINDS: frozenset[str] = frozenset({"letter", "settlement_statement"})

#: The kinds a queued job makes and reads these rules for, so a rule for only
#: chat-made kinds is never called in effect by a lane.
LANE_KINDS: frozenset[str] = frozenset(k for k in KINDS if k not in CHAT_KINDS)

#: How each kind is said to a person, singular and plural.
KIND_WORDS: dict[str, tuple[str, str]] = {
    "mediation_brief": ("mediation brief", "mediation briefs"),
    "discovery_set": ("set of discovery requests", "sets of discovery requests"),
    "discovery_response": ("discovery response", "discovery responses"),
    "memo": ("memo", "memos"),
    "depo_outline": ("deposition outline", "deposition outlines"),
    "pleadings_chart": ("pleadings chart", "pleadings charts"),
    "osc_response": ("response to an Order to Show Cause", "responses to an Order to Show Cause"),
    "demand_letter": ("demand letter", "demand letters"),
    "letter": ("letter", "letters"),
    "settlement_statement": ("settlement statement", "settlement statements"),
}

#: Who a document is written for. A rule may be limited to one reader; a rule
#: with none covers every reader. The job lanes pass each document's reader, the
#: document-kind registry's (``operator_connector_sdk/library/readers.py``), so a
#: reader-scoped rule reaches only documents for that reader (:func:`applicable`).
READERS: tuple[str, ...] = (
    "client",
    "adjuster",
    "opposing_counsel",
    "mediator",
    "vendor",
    "internal",
    "court",
)

#: The served set types a discovery-response rule may be limited to: the keys
#: of the drafting lane's ``drafting/set_types.py`` ``SET_TYPES``, in its order
#: (a runner test pins the two equal). A rule with no ``set_types`` covers every
#: set, exactly as before they were recorded.
SET_TYPES: tuple[str, ...] = (
    "special_interrogatories",
    "requests_for_production",
    "form_interrogatories",
    "requests_for_admission",
)

#: The document kinds whose units carry a set type, so the only kinds a
#: ``set_types`` limit may ride on. A rule naming set types and no such kind
#: is refused: the limit would bind nothing.
SET_TYPE_KINDS: tuple[str, ...] = ("discovery_response",)

#: How each set type is said to a person.
SET_TYPE_WORDS: dict[str, str] = {
    "special_interrogatories": "special interrogatories",
    "requests_for_production": "requests for production",
    "form_interrogatories": "form interrogatories",
    "requests_for_admission": "requests for admission",
}

#: How each reader is said to a person.
READER_WORDS: dict[str, str] = {
    "client": "the client",
    "adjuster": "an adjuster",
    "opposing_counsel": "opposing counsel",
    "mediator": "the mediator",
    "vendor": "a vendor",
    "internal": "the firm's own people",
    "court": "the court",
}

NONE = "none"
OK = "ok"
UNUSABLE = "unusable"

#: The heading the rules arrive under in what a job sends the model.
BLOCK_HEADING = (
    "## THE FIRM'S STANDING RULES (said by the firm and confirmed by it; binding on this document. "
    "Where a rule and anything above disagree, the rule is the firm's later instruction and wins)"
)


@dataclass(frozen=True)
class Store:
    status: str
    rules: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""


def _unusable(reason: str) -> Store:
    return Store(UNUSABLE, [], reason)


def name_key(name: Any) -> str:
    """An attorney's name as two sources are compared: spacing and case folded."""
    return " ".join(str(name or "").split()).casefold()


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)


def _rule_problems(rule: Any) -> list[str]:
    if not isinstance(rule, dict) or not isinstance(rule.get("rule_id"), str):
        return ["a rule has no id"]
    rid = rule["rule_id"]
    if not isinstance(rule.get("text"), str) or not rule["text"].strip():
        return [f"rule {rid} has no text"]
    if not _strings(rule.get("wording")):
        return [f"rule {rid} has no wording list"]
    kinds = rule.get("doc_kinds")
    if not _strings(kinds) or not kinds or any(not KIND_SLUG.match(k) for k in kinds):
        return [f"rule {rid} names a malformed document kind"]
    attorney = rule.get("attorney")
    if attorney is not None and (not isinstance(attorney, str) or not attorney.strip()):
        return [f"rule {rid} has a malformed attorney"]
    reader = rule.get("reader")
    if reader is not None and reader not in READERS:
        return [f"rule {rid} names no known reader"]
    return _later_problems(rid, rule)


def _later_problems(rid: str, rule: dict[str, Any]) -> list[str]:
    """The keys recorded since the first schema, each optional: ``set_types``
    (known set types), ``replaces`` and ``aliases`` (rule ids), ``stated_on``
    (the date the firm reads). A reader older than these ignores them. A
    ``scope`` is never looked at here: one bad one must not stop every job."""
    set_types = rule.get("set_types")
    if set_types is not None and (
        not _strings(set_types) or not set_types or any(t not in SET_TYPES for t in set_types)
    ):
        return [f"rule {rid} names no known set type"]
    for key in ("replaces", "aliases"):
        if rule.get(key) is not None and not _strings(rule[key]):
            return [f"rule {rid} has a malformed {key} list"]
    stated_on = rule.get("stated_on")
    if stated_on is not None and (not isinstance(stated_on, str) or not stated_on.strip()):
        return [f"rule {rid} has a malformed stated_on"]
    return []


def _manifest_entry(root: Path) -> tuple[Any, Store | None]:
    """``(entry, None)`` or ``(None, the answer)`` when the manifest settles it."""
    try:
        raw = (root / MANIFEST).read_text("utf-8")
    except FileNotFoundError:
        if (root / WORDING_REL).exists():
            return None, _unusable("wording.json has no manifest beside it")
        return None, Store(NONE)
    except (OSError, ValueError) as exc:
        return None, _unusable(f"the manifest cannot be read: {type(exc).__name__}")
    try:
        manifest = json.loads(raw)
    except ValueError:
        return None, _unusable("the manifest is not valid JSON")
    if not isinstance(manifest, dict):
        return None, _unusable("the manifest is not an object")
    section = manifest.get(MANIFEST_KEY) or {}
    return (section.get(WORDING_REL) if isinstance(section, dict) else None), None


def read(spec_dir: str | Path) -> Store:
    """What the spec store holds for the job lanes. Never raises."""
    root = Path(spec_dir)
    entry, settled = _manifest_entry(root)
    if settled is not None:
        return settled
    try:
        blob = (root / WORDING_REL).read_bytes()
    except FileNotFoundError:
        return _unusable("the manifest names wording.json and it is gone") if entry else Store(NONE)
    except OSError as exc:
        return _unusable(f"wording.json cannot be read: {type(exc).__name__}")
    if not isinstance(entry, dict):
        return _unusable("wording.json is present and the manifest does not name it")
    if entry.get("sha256") != hashlib.sha256(blob).hexdigest():
        return _unusable("wording.json does not match the digest in the manifest")
    try:
        doc = json.loads(blob.decode("utf-8"))
    except ValueError:
        return _unusable("wording.json is not valid JSON")
    if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
        return _unusable("wording.json is not the schema this code reads")
    rules = doc.get("rules")
    if not isinstance(rules, list):
        return _unusable("wording.json has no rule list")
    found = [p for rule in rules for p in _rule_problems(rule)]
    if found:
        return _unusable("; ".join(found)[:200])
    return Store(OK, rules)


def applicable(
    rules: list[dict[str, Any]], kind: str, attorney: Any = None, reader: str | None = None
) -> list[dict[str, Any]]:
    """The rules a document of ``kind`` in ``attorney``'s name, for ``reader``, follows.

    A rule covers a document only when its kinds name the document's kind, when
    it names an attorney that attorney is the document's, and when it names a
    reader that reader is the document's. A document whose attorney or reader is
    unknown follows only the rules that name none, so a scoped rule never leaks
    into a document that cannot say it is in scope. A rule with nothing to say
    in words (every clause is layout, applied by code) is skipped. Oldest first.
    """
    who = name_key(attorney)
    out: list[dict[str, Any]] = []
    for rule in rules or ():
        if kind not in (rule.get("doc_kinds") or ()):
            continue
        named = rule.get("attorney")
        if named is not None and (not who or name_key(named) != who):
            continue
        scoped = rule.get("reader")
        if scoped is not None and scoped != reader:
            continue
        if not rule.get("wording"):
            continue
        out.append(rule)
    return out


def block(rules: list[dict[str, Any]]) -> str:
    """The rules as a job sends them to the model, or ``""`` for none."""
    if not rules:
        return ""
    lines = [BLOCK_HEADING, ""]
    for rule in rules:
        lines.append(
            f"- [rule {rule['rule_id']}] " + " ".join(str(w).strip() for w in rule["wording"])
        )
    return "\n".join(lines)


def kind_words(kind: str) -> tuple[str, str]:
    """How ``kind`` is said, singular and plural. A kind this release does not
    know is said as its name, underscores as spaces, both ways: never raises."""
    said = KIND_WORDS.get(kind)
    if said is not None:
        return said
    plain = " ".join(str(kind).replace("_", " ").split())
    return plain, plain


def kind_named(said: Any) -> str:
    """The kind of :data:`KINDS` that ``said`` spells, whatever its case, spaces or hyphens; ``""`` for any other
    words, a plural or a name with more after it included: those stay as they were said."""
    name = "_".join(said.replace("-", " ").lower().split()) if isinstance(said, str) else ""
    return name if name in KINDS else ""


def scope_words(said: Any) -> str:
    """``said`` as a scope is kept: on one line, a name's underscores as spaces;
    ``""`` when it is no text, has no letter or digit, has a character that does not
    print or is longer than :data:`SCOPE_MAX`."""
    words = " ".join(said.replace("_", " ").split()) if isinstance(said, str) else ""
    says = words.isprintable() and any(c.isalnum() for c in words)
    return words if says and len(words) <= SCOPE_MAX else ""


def in_order(kinds: Any) -> list[str]:
    """``kinds`` as they are said: the known in the registry's order, then each
    well-formed kind this release does not know, in its own order, once."""
    given = [] if isinstance(kinds, str) else [k for k in (kinds or ()) if isinstance(k, str)]
    later = [k for k in given if k not in KINDS and KIND_SLUG.match(k)]
    return [k for k in KINDS if k in given] + list(dict.fromkeys(later))


def kinds_said(kinds: list[str] | tuple[str, ...]) -> str:
    """``mediation briefs and memos``: the kinds in the registry's order, plural."""
    words = [kind_words(k)[1] for k in in_order(kinds)]
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


__all__ = [
    "AS_SAID",
    "BLOCK_HEADING",
    "KINDS",
    "KIND_WORDS",
    "CHAT_KINDS",
    "LANE_KINDS",
    "MANIFEST",
    "MANIFEST_KEY",
    "NONE",
    "OK",
    "READERS",
    "READER_WORDS",
    "RULE_CLASS",
    "SCHEMA_VERSION",
    "SCOPE_MAX",
    "SET_TYPES",
    "KIND_SLUG",
    "SET_TYPE_KINDS",
    "SET_TYPE_WORDS",
    "UNUSABLE",
    "WORDING_NAME",
    "WORDING_REL",
    "Store",
    "applicable",
    "block",
    "in_order",
    "kind_named",
    "kind_words",
    "kinds_said",
    "name_key",
    "read",
    "scope_words",
]
