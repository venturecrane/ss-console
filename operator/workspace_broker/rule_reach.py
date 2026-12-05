"""The reach of a firm rule, as the broker carries it: shape only.

A firm rule about the firm's documents may name the document kinds it covers
and the attorney whose documents it covers (2026-11-06). WHICH kinds and whose
documents is the seat's question, decided in code against the requester's own
words (overlay ``shared/rule_reach.py``) and re-checked by the intake and the
spec applier (overlay ``shared/wording_rules.py``). The broker cannot read the
seat's registry, so it checks only that the two fields are well formed and
carries them from the proposal row to the committed adjustment unchanged: what
the person confirmed is what is installed.

SET TYPES (2026-12-02). A discovery-response rule may name the served sets it
covers (``set_types``, the runner's ``drafting/set_types.py`` keys). Only SMD's
recorder carries one, because only it holds the email to check it against: each
set type must be named in the sender's own words (:data:`SET_TYPE_WORDS`,
:func:`set_types_named`), else the record is refused, never widened to every
set. The agent's propose path has no such check, so a ``set_types`` there is
refused rather than dropped (``set_types_checked`` false).

THE KIND OF RULE (2026-12-03). A rule may carry its kind (``kind``, one of
:data:`RULE_KINDS`): how a job applies it, and whether one can. The caller
may name it (SMD's recorder ``--kind``, the agent's ``subject.kind``); the
seat's intake sorts every rule from its words either way, keeping a named kind
only where the words bear it (overlay ``shared/wording_rules.py`` ``kind_checked``). The broker
checks only its shape and carries it to the adjustment. It is not reach: two
rules of the same words and reach are one rule whatever their kinds
(:func:`canon_subject`).
"""

from __future__ import annotations

import re
from typing import Any

from .establishment_validation import EstablishmentValidationError, _require_class_slug, _require_property

_KIND = re.compile(r"\A[a-z0-9_]{1,40}\Z")
MAX_KINDS = 10
MAX_ATTORNEY_CHARS = 120

#: The served set types, in the runner's order (``drafting/set_types.py``
#: ``SET_TYPES``; ``test_the_broker_set_types_are_the_runners`` pins the two).
SET_TYPES: tuple[str, ...] = (
    "special_interrogatories",
    "requests_for_production",
    "form_interrogatories",
    "requests_for_admission",
)
#: The kinds of rule (overlay ``shared/wording_rules_store.py`` ``RULE_KINDS``;
#: ``test_the_broker_rule_kinds_are_the_stores`` pins the two).
RULE_KINDS: tuple[str, ...] = ("written", "word_search", "layout", "judgment", "exhibits", "none")
#: The document kinds a set type may narrow.
SET_TYPE_KINDS = frozenset({"discovery_response"})
#: Each set type's names in a sender's own words, matched against the words
#: lowered, apostrophes dropped and every other mark a space
#: (:func:`_plain_words`). "Interrogatories" alone names neither kind of
#: interrogatory, so it names no set type.
SET_TYPE_WORDS: dict[str, re.Pattern[str]] = {
    "special_interrogatories": re.compile(r"\bspecial (?:interrogator(?:y|ies)|rogs?)\b|\bsrogs?\b"),
    "requests_for_production": re.compile(
        r"\brequests? for (?:the )?production\b|\bproduction (?:requests?|responses?|answers?)\b"
        r"|\brfps?\b|\bdocument (?:requests?|demands?)\b|\bdemands? for (?:inspection|production)\b"
    ),
    "form_interrogatories": re.compile(r"\bform (?:interrogator(?:y|ies)|rogs?)\b|\bfrogs?\b"),
    "requests_for_admission": re.compile(
        r"\brequests? for admissions?\b|\badmissions? (?:requests?|responses?|answers?)\b|\brfas?\b"
        r"|\b(?:responses?|answers?) to (?:the |our |their )?admissions?\b"
    ),
}
#: How a set type is said back to SMD in a refusal.
SET_TYPE_SAID = {k: k.replace("_", " ") for k in SET_TYPES}
_APOSTROPHES = str.maketrans({"‘": "'", "’": "'"})


def _plain_words(text: str) -> str:
    """Lowered, curly quotes straightened, apostrophes dropped, other marks spaces."""
    lowered = text.translate(_APOSTROPHES).casefold().replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", lowered).split())


def set_types_named(text: str) -> tuple[str, ...]:
    """The set types the words name, in :data:`SET_TYPES` order."""
    words = _plain_words(text)
    return tuple(k for k in SET_TYPES if SET_TYPE_WORDS[k].search(words))


def _set_types(raw: Any, kinds: list[str] | None, checked: bool) -> list[str]:
    if not checked:
        raise EstablishmentValidationError(
            "subject.set_types is recorded only by SMD's recorder, which checks it against the email; "
            "nothing was recorded"
        )
    if (
        not isinstance(raw, list)
        or not raw
        or len(set(raw)) != len(raw)
        or not all(isinstance(t, str) and t in SET_TYPES for t in raw)
    ):
        raise EstablishmentValidationError(
            f"subject.set_types must be a list of distinct set types from {list(SET_TYPES)}"
        )
    if not kinds or not SET_TYPE_KINDS & set(kinds):
        raise EstablishmentValidationError("subject.set_types needs discovery_response among subject.doc_kinds")
    return list(raw)


def reach_of(subject_raw: dict[str, Any], *, set_types_checked: bool = False) -> dict[str, Any]:
    """``{doc_kinds?, attorney?, reader?, set_types?, kind?}`` from a proposal's subject,
    each only when given. ``set_types`` only when the caller checked it against
    the sender's own words (``set_types_checked``); otherwise it is refused."""
    out: dict[str, Any] = {}
    kinds = subject_raw.get("doc_kinds")
    if kinds is not None:
        if (
            not isinstance(kinds, list)
            or not kinds
            or len(kinds) > MAX_KINDS
            or len(set(kinds)) != len(kinds)
            or not all(isinstance(k, str) and _KIND.match(k) for k in kinds)
        ):
            raise EstablishmentValidationError(
                f"subject.doc_kinds must be a list of 1 to {MAX_KINDS} distinct kind slugs"
            )
        out["doc_kinds"] = list(kinds)
    attorney = subject_raw.get("attorney")
    if attorney is not None:
        if (
            not isinstance(attorney, str)
            or not attorney.strip()
            or len(attorney) > MAX_ATTORNEY_CHARS
            or "\n" in attorney
            or "\r" in attorney
        ):
            raise EstablishmentValidationError("subject.attorney must be one line naming the attorney")
        if "doc_kinds" not in out:
            raise EstablishmentValidationError("subject.attorney needs subject.doc_kinds beside it")
        out["attorney"] = " ".join(attorney.split())
    reader = subject_raw.get("reader")
    if reader is not None:
        if not isinstance(reader, str) or not _KIND.match(reader):
            raise EstablishmentValidationError("subject.reader must be one reader slug")
        if "doc_kinds" not in out:
            raise EstablishmentValidationError("subject.reader needs subject.doc_kinds beside it")
        out["reader"] = reader
    if subject_raw.get("set_types") is not None:
        out["set_types"] = _set_types(subject_raw["set_types"], out.get("doc_kinds"), set_types_checked)
    kind = subject_raw.get("kind")
    if kind is not None:
        if not isinstance(kind, str) or kind not in RULE_KINDS:
            raise EstablishmentValidationError(f"subject.kind must be one of {list(RULE_KINDS)}")
        if "doc_kinds" not in out:
            raise EstablishmentValidationError("subject.kind needs subject.doc_kinds beside it")
        out["kind"] = kind
    return out


def firm_subject(subject_raw: dict[str, Any], *, set_types_checked: bool = False) -> dict[str, Any]:
    """A firm rule's subject: its class and property, and its reach when given."""
    return {
        "output_class": _require_class_slug(subject_raw.get("output_class")),
        "property": _require_property(subject_raw.get("property")),
        **reach_of(subject_raw, set_types_checked=set_types_checked),
    }


#: The fields an adjustment carries from its row's subject: the reach, and the kind of rule.
REACH_KEYS = ("doc_kinds", "attorney", "reader", "set_types", "kind")


def canon_subject(subject: Any) -> dict[str, Any]:
    """A subject as two are compared: its document kinds and set types in sorted
    order, its kind of rule left out (the same words at the same reach are one
    rule, whatever kind each was named)."""
    if not isinstance(subject, dict):
        return {}
    plain = {k: v for k, v in subject.items() if k != "kind"}
    return {**plain, **{k: sorted(plain[k]) for k in ("doc_kinds", "set_types") if plain.get(k)}}


def adjustment_for(
    row: dict[str, Any],
    applied_by: str,
    at: str,
    *,
    stated_at: str = "",
    replaces: list[str] | tuple[str, ...] = (),
    refers_to: str = "",
) -> dict[str, Any]:
    """The committed adjustment for a confirmed rule row. The reach the person was
    shown and confirmed is carried from the row unchanged; absent on a rule without.

    SMD's recorder adds three (2026-12-02): ``stated_at``, the email's received
    time, is the adjustment's ``at`` (the ordering key the store keeps), and an
    empty one leaves ``at`` (now), since an empty ``at`` refuses the whole spec
    document; ``replaces``, the installed rules this one takes the place of,
    which the root intake re-checks before dropping any; ``refers_to``, the
    sentence a pointing rule's text opens with, so the root can compare the
    rule's own part with a bare one it replaces."""
    subject = row["subject"]
    return {
        "id": row["proposal_id"],
        "text": row["text"],
        "sha256": row["text_sha256"],
        "instructed_by": row["instructed_by"],
        "applied_by": applied_by,
        "at": stated_at or at,
        **{k: subject[k] for k in REACH_KEYS if k in subject},
        **({"replaces": list(replaces)} if replaces else {}),
        **({"refers_to": refers_to} if refers_to else {}),
    }


__all__ = [
    "MAX_ATTORNEY_CHARS",
    "MAX_KINDS",
    "REACH_KEYS",
    "RULE_KINDS",
    "SET_TYPES",
    "SET_TYPE_KINDS",
    "SET_TYPE_SAID",
    "SET_TYPE_WORDS",
    "adjustment_for",
    "canon_subject",
    "firm_subject",
    "reach_of",
    "set_types_named",
]
