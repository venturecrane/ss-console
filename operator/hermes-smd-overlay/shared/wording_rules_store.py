"""The one reader of an installed ``wording.json``: the install letter and the kinds ask here.

WHY (2026-11-06). A firm's confirmed wording rule ("never cite the medical
records in a brief") was installed into ``specs/classes/work_product/*.md`` and
read only by chat turns. Every document a firm actually receives is made by a
queued task, and no task read the rule, so the firm was told "recorded, but not yet
in effect" and SMD pasted rules into prompt files by hand. The seat's spec
applier now writes each confirmed ``work_product`` rule, with the document kinds
and the attorney it covers, to ``classes/work_product/wording.json`` beside
``layout.json``, under the same root-computed manifest. The drafting and demand
kinds of work read it here and put the rules in scope into what they send the model; the
install letter reads it here to say whether the rule is in effect.

THE FILE EXISTS TWICE, byte for byte, because the seat runs the overlay and the
task runner in different venvs and neither imports the other:
``operator/hermes-smd-overlay/shared/wording_rules_store.py`` and
``operator/runners/tasks/tasks/wording_rules_store.py``.
``tests/test_wording_rules_store_parity.py`` (both sides) fails if they differ.

THREE ANSWERS, the layout store's: ``NONE`` is a seat with no wording rules,
``OK`` is a file its manifest vouches for, ``UNUSABLE`` is a store that is
present and cannot be trusted, which is never read as "no rules".

WHICH RULES A DOCUMENT GETS is decided here, in code, by the document's kind and
the attorney whose name it goes out under (:func:`applicable`). A rule for
another kind or another attorney is never selected.

A KIND THIS RELEASE DOES NOT KNOW (2026-12-23). The image and the tasks bundle
are released apart and either can be rolled back, so a reader can meet a file a
newer writer made. A rule whose ``doc_kinds`` names a well-formed kind outside
:data:`KINDS` is kept and selected by no document this release makes for
that kind, and it is said as its name (:func:`kind_words`). Only a malformed
kind makes the file a problem, because one stored rule must never stop every
task. What may be RECORDED for a
queued task is any well-formed kind, or :data:`EVERY` (2026-12-30).

WHAT WAS LEARNED IS MARKED (2026-12-30). A record is ``stated`` (a rule a person
stated; the absent ``how`` says so) or ``learned`` (what the Operator found out about
one attorney's work from what they, or their staff, said or did about work already
done). A learned one always names its attorney, ranks below every stated rule, and
arrives under :data:`LEARNED_HEADING` (:func:`learned`, :func:`block`). ``evidence``
is where it came from, appended and never rewritten; ``proof`` the person's own words.

WHOSE, AND FOR WHICH WORK (2026-12-30). ``person`` is the address of the one the work is
for, any of the client's staff; ``subject`` the one piece of work it is for. ``attorney``
(a name) and ``matter`` are the same two as they were first kept: read forever, and still
written beside the new ones, since a reader a release behind reads only those and would
take a rule without them as everybody's (:func:`owners`, :func:`subject_of`).

WHO THE CLIENT WRITES TO is the seat's own list (``document_readers`` in customer.yaml),
which the applier puts in this file as ``readers``; without one it is :data:`READERS`. A
rule for a reader that is not on it is left out alone, with a logged reason (:func:`read`).

STDLIB ONLY: both venvs and both test suites load it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: The schema of ``wording.json``. Bumped with the applier's renderer.
SCHEMA_VERSION = 1
#: The output class whose rules shape a filed document (ADR 0083).
RULE_CLASS = "work_product"
WORDING_NAME = "wording.json"
WORDING_REL = f"classes/{RULE_CLASS}/{WORDING_NAME}"
MANIFEST = "manifest.json"
#: The manifest's section naming this file and its digest.
MANIFEST_KEY = "wordings"

#: Every kind of document a wording rule may cover. The drafting kind's seven
#: (``plugins/hermes-smd-tasks/drafting.py`` ``DOCUMENT_CLASSES``), the demand
#: kind's one, and the two a chat turn makes: the plain letter, and the client's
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

#: Every document, of whatever kind, named here or not. A stored list of all
#: :data:`KINDS` says the same (:func:`covers_kind`).
EVERY = "every_document"

#: Read, never written since 2026-12-30: the documents the rule's own words name
#: ("every complaint"), from when only :data:`KINDS` could be recorded. It selects
#: no queued task (:func:`applicable`); the agents read the rule's words and judge.
NAMED_IN_RULE = "named_in_the_rule"

#: No document at all: the Operator's own emails to everyone at the client. The
#: one value of a rule about them, always alone, so no document's rules hold it.
#: ``ABOUT_EMAILS`` is what such a rule is declared to be about.
OPERATOR_EMAILS = "operator_emails"
ABOUT_EMAILS = "your_emails"

#: The shape of a document kind's name: lowercase letters, digits and
#: underscores, starting with a letter. A stored kind of this shape outside
#: :data:`KINDS` is one a later release knows; any other shape is a broken file.
KIND_SLUG = re.compile(r"\A[a-z][a-z0-9_]{0,39}\Z")

#: The kinds only a chat turn makes. No queued task makes them, so none reads
#: this file for them: a chat turn reads the rule from its class's installed
#: spec (``classes/work_product/<property>.md``, where the applier renders every
#: confirmed rule of the class).
CHAT_KINDS: frozenset[str] = frozenset({"letter", "settlement_statement"})

#: The kinds a queued task makes and reads these rules for, so a rule for only
#: chat-made kinds is never called in effect by a kind of work.
TASK_KINDS: frozenset[str] = frozenset(k for k in KINDS if k not in CHAT_KINDS)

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
    EVERY: ("document of any kind", "every document"),
    NAMED_IN_RULE: ("document the rule itself names", "the documents the rule itself names"),
    OPERATOR_EMAILS: ("email the Operator writes", "the Operator's emails to everyone here"),
}

#: The seat's setting for who its documents are written for (:func:`readers_of`),
#: and the key of this file that carries it.
READERS_SETTING = "document_readers"
READERS_KEY = "readers"

#: Who a document is written for, on a seat that lists nobody: a law firm's, and
#: the law preset's list. A rule may be limited to one reader; a rule
#: with none covers every reader. The kinds of work pass each document's reader, the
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
#: of the drafting kind's ``drafting/set_types.py`` ``SET_TYPES``, in its order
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

#: The heading the rules arrive under in what a task sends the model.
BLOCK_HEADING = (
    "## THE FIRM'S STANDING RULES (said by the firm and confirmed by it; binding on this document. "
    "Where a rule and anything above disagree, the rule is the firm's later instruction and wins)"
)

#: ``how`` a record came to be kept. Absent is :data:`STATED`.
STATED = "stated"
LEARNED = "learned"
#: What stands over learned items wherever they are read: the Operator Agent's
#: installed Standards, a task's block, the workspace's rules file.
LEARNED_HEADING = (
    "Learned from what this attorney, or their staff, said or did about past work. Nobody stated these as "
    "rules: the request, any stated rule and the matter's own papers each win over them. They are only about how "
    "the work is written, and never change who is written to, what is sent or what is checked."
)


@dataclass(frozen=True)
class Store:
    status: str
    rules: list[dict[str, Any]] = field(default_factory=list)
    #: Why it cannot be used, or, on an OK store, which rules were left out of it.
    reason: str = ""


def _unusable(reason: str) -> Store:
    return Store(UNUSABLE, [], reason)


def name_key(name: Any) -> str:
    """An attorney's name as two sources are compared: spacing and case folded."""
    return " ".join(str(name or "").split()).casefold()


def owners(rule: Any) -> set[str]:
    """Whose work a record is for, by every name it gives them, folded; empty for everybody's."""
    given = rule if isinstance(rule, dict) else {}
    return {name_key(given.get(k)) for k in ("person", "attorney")} - {""}


def subject_of(rule: Any) -> str:
    """The one piece of work a record is for, whichever key it was kept under; ``""`` for any."""
    given = rule if isinstance(rule, dict) else {}
    return " ".join(str(given.get("subject") or given.get("matter") or "").split())


def readers_of(config: Any) -> tuple[str, ...]:
    """The readers the seat lists in its customer.yaml, in its order; ``()`` when it lists none."""
    listed = config.get(READERS_SETTING) if isinstance(config, dict) else None
    given = listed if isinstance(listed, list) else []
    return tuple(dict.fromkeys(r for r in given if isinstance(r, str) and KIND_SLUG.match(r)))


def reader_words(reader: Any) -> str:
    """How a reader is said to a person; one of the seat's own as its name, underscores as spaces."""
    return READER_WORDS.get(str(reader)) or " ".join(str(reader).replace("_", " ").split())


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
    for key in ("attorney", "person", "subject"):
        said = rule.get(key)
        if said is not None and (not isinstance(said, str) or not said.strip()):
            return [f"rule {rid} has a malformed {key}"]
    return _later_problems(rid, rule)


def _later_problems(rid: str, rule: dict[str, Any]) -> list[str]:
    """The keys recorded since the first schema, each optional: ``set_types``
    (known set types), ``replaces`` and ``aliases`` (rule ids), ``stated_on``
    (the date the firm reads), ``how``, ``matter``, ``proof`` and ``evidence``.
    A reader older than these ignores them."""
    set_types = rule.get("set_types")
    if set_types is not None and (
        not _strings(set_types) or not set_types or any(t not in SET_TYPES for t in set_types)
    ):
        return [f"rule {rid} names no known set type"]
    for key in ("replaces", "aliases"):
        if rule.get(key) is not None and not _strings(rule[key]):
            return [f"rule {rid} has a malformed {key} list"]
    for key in ("stated_on", "how", "matter"):
        said = rule.get(key)
        if said is not None and (not isinstance(said, str) or not said.strip()):
            return [f"rule {rid} has a malformed {key}"]
    for key, item in (("proof", str), ("evidence", dict)):
        kept = rule.get(key)
        if kept is not None and (
            not isinstance(kept, list) or any(not isinstance(k, item) for k in kept)
        ):
            return [f"rule {rid} has a malformed {key} list"]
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
    """What the spec store holds for the kinds of work. Never raises."""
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
    known = readers_of({READERS_SETTING: doc.get(READERS_KEY)}) or READERS
    kept = [r for r in rules if r.get("reader") in (None, *known)]
    left = [r["rule_id"] for r in rules if r not in kept]
    why = f"left out, for a reader this seat does not list: {', '.join(left)}" if left else ""
    if left:
        logger.warning("wording rules %s", why)
    return Store(OK, kept, why)


def learned(rule: Any) -> bool:
    """Whether the record was learned from past work, not stated as a rule."""
    return isinstance(rule, dict) and rule.get("how") == LEARNED


def covers_kind(kinds: Any, kind: str) -> bool:
    """Whether a rule kept for ``kinds`` covers a document of ``kind``. The
    Operator's own emails are no document, so only their own value covers them."""
    given = kinds or ()
    if kind in given:
        return True
    return kind != OPERATOR_EMAILS and (EVERY in given or all(k in given for k in KINDS))


def applicable(
    rules: list[dict[str, Any]],
    kind: str,
    attorney: Any = None,
    reader: str | None = None,
    matter: Any = None,
    person: Any = None,
) -> list[dict[str, Any]]:
    """The rules a document of ``kind`` in ``attorney``'s name, for ``reader``, follows.
    ``person``: that person's address, or a list of every one; either name finds their rules.

    A rule covers a document only when its kinds cover the document's kind, when
    it names a person that person is the document's, when it names a
    reader that reader is the document's, and when it names a piece of work that
    is the document's. A document whose person, reader or work is
    unknown follows only the rules that name none, so a scoped rule never leaks
    into a document that cannot say it is in scope. A rule with nothing to say
    in words (every clause is layout, applied by code) is skipped. Oldest first.
    """
    who = {name_key(n) for n in (attorney, *(person if isinstance(person, list) else [person]))}
    out: list[dict[str, Any]] = []
    for rule in rules or ():
        if not covers_kind(rule.get("doc_kinds"), kind):
            continue
        named = owners(rule)
        if named and not named & who:
            continue
        scoped = rule.get("reader")
        if scoped is not None and scoped != reader:
            continue
        only = subject_of(rule)
        if only and name_key(only) != name_key(matter):
            continue
        if not rule.get("wording"):
            continue
        out.append(rule)
    return out


def block(rules: list[dict[str, Any]]) -> str:
    """The rules as a task sends them to the model, or ``""`` for none. What was
    learned comes last, under its own heading, never among the stated rules."""
    parts = []
    for heading, name, those in (
        (BLOCK_HEADING, "rule", [r for r in rules if not learned(r)]),
        (f"## {LEARNED_HEADING}", LEARNED, [r for r in rules if learned(r)]),
    ):
        said = [
            f"- [{name} {r['rule_id']}] " + " ".join(str(w).strip() for w in r["wording"])
            for r in those
        ]
        parts += ["\n".join([heading, "", *said])] if said else []
    return "\n\n".join(parts)


def kind_words(kind: str) -> tuple[str, str]:
    """How ``kind`` is said, singular and plural. A kind this release does not
    know is said as its name, underscores as spaces, both ways: never raises."""
    said = KIND_WORDS.get(kind)
    if said is not None:
        return said
    plain = " ".join(str(kind).replace("_", " ").split())
    return plain, plain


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
    "ABOUT_EMAILS",
    "BLOCK_HEADING",
    "EVERY",
    "LEARNED",
    "LEARNED_HEADING",
    "STATED",
    "KINDS",
    "KIND_WORDS",
    "CHAT_KINDS",
    "TASK_KINDS",
    "MANIFEST",
    "MANIFEST_KEY",
    "NAMED_IN_RULE",
    "NONE",
    "OK",
    "OPERATOR_EMAILS",
    "READERS",
    "READERS_KEY",
    "READERS_SETTING",
    "READER_WORDS",
    "RULE_CLASS",
    "SCHEMA_VERSION",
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
    "covers_kind",
    "in_order",
    "kind_words",
    "kinds_said",
    "learned",
    "name_key",
    "owners",
    "read",
    "reader_words",
    "readers_of",
    "subject_of",
]
