"""The reach of a firm rule, as the broker carries it: shape only.

A firm rule about the firm's documents may name the document kinds it covers
and the attorney whose documents it covers (2026-11-06). WHICH kinds and whose
documents is the seat's question (``rule_reach_said``), re-checked by the intake
and the spec applier (overlay ``shared/wording_rules.py``). The broker cannot read the
seat's registry, so it checks only that the two fields are well formed and
carries them from the proposal row to the committed adjustment unchanged: what
the person confirmed is what is installed.

KEPT AS SAID (2026-12-29). A rule for documents outside those kinds carries the
plain words for which they are (``scope``), one line. They are the person's own
meaning: no code reads them, and they go into no audit row (:func:`logged`).

SET TYPES (2026-12-02). A discovery-response rule may name the served sets it
covers (``set_types``, the runner's ``drafting/set_types.py`` keys). Only SMD's
recorder gives them; whether the sender meant those sets is SMD's to read in the
dry run.
"""

from __future__ import annotations

import re
from typing import Any

from .establishment_validation import EstablishmentValidationError, _require_class_slug, _require_property

_KIND = re.compile(r"\A[a-z0-9_]{1,40}\Z")
MAX_KINDS = 10
MAX_ATTORNEY_CHARS = 120
#: The store's ``SCOPE_MAX`` (a test pins the two).
MAX_SCOPE_CHARS = 80

#: The served set types, in the runner's order (``drafting/set_types.py``
#: ``SET_TYPES``; ``test_the_broker_set_types_are_the_runners`` pins the two).
SET_TYPES: tuple[str, ...] = (
    "special_interrogatories",
    "requests_for_production",
    "form_interrogatories",
    "requests_for_admission",
)
#: The document kinds a set type may narrow.
SET_TYPE_KINDS = frozenset({"discovery_response"})


def _set_types(raw: Any, kinds: list[str] | None) -> list[str]:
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


def reach_of(subject_raw: dict[str, Any]) -> dict[str, Any]:
    """``{doc_kinds?, scope?, attorney?, reader?, set_types?}`` from a proposal's subject,
    each only when given."""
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
    scope = subject_raw.get("scope")
    if scope is not None:
        said = isinstance(scope, str) and scope.isprintable() and any(c.isalnum() for c in scope)
        if not said or " ".join(scope.split()) != scope or len(scope) > MAX_SCOPE_CHARS:
            raise EstablishmentValidationError(
                f"subject.scope must be words on one line, at most {MAX_SCOPE_CHARS} characters"
            )
        if "doc_kinds" not in out:
            raise EstablishmentValidationError("subject.scope needs subject.doc_kinds beside it")
        out["scope"] = scope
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
        out["set_types"] = _set_types(subject_raw["set_types"], out.get("doc_kinds"))
    return out


def firm_subject(subject_raw: dict[str, Any]) -> dict[str, Any]:
    """A firm rule's subject: its class and property, and its reach when given."""
    return {
        "output_class": _require_class_slug(subject_raw.get("output_class")),
        "property": _require_property(subject_raw.get("property")),
        **reach_of(subject_raw),
    }


#: The reach fields an adjustment carries from its row's subject.
REACH_KEYS = ("doc_kinds", "scope", "attorney", "reader", "set_types")


def logged(subject: dict[str, Any]) -> dict[str, Any]:
    """A subject as an audit row carries it: never a person's free words (``scope``, which there says what kind of
    record the row is)."""
    return {k: v for k, v in subject.items() if k != "scope"}


def canon_subject(subject: Any) -> dict[str, Any]:
    """A subject as two are compared: its document kinds and set types in sorted order, ``scope`` in one case."""
    if not isinstance(subject, dict):
        return {}
    in_order = {k: sorted(subject[k]) for k in ("doc_kinds", "set_types") if subject.get(k)}
    return {**subject, **in_order, **({"scope": subject["scope"].casefold()} if subject.get("scope") else {})}


def adjustment_for(
    row: dict[str, Any],
    applied_by: str,
    at: str,
    *,
    stated_at: str = "",
    replaces: list[str] | tuple[str, ...] = (),
    refers_to: str = "",
    applied_as: str = "",
) -> dict[str, Any]:
    """The committed adjustment for a confirmed rule row. The reach the person was
    shown and confirmed is carried from the row unchanged; absent on a rule without.

    SMD's recorder adds three (2026-12-02): ``stated_at``, the email's received
    time, is the adjustment's ``at`` (the ordering key the store keeps), and an
    empty one leaves ``at`` (now), since an empty ``at`` refuses the whole spec
    document; ``replaces``, the installed rules this one takes the place of,
    which the root intake re-checks before dropping any; ``refers_to``, the
    words of the email a rule's text opens with before its last piece, so the root
    can compare that piece with a bare one it replaces. ``applied_as`` (2026-12-22):
    what the installed rule says applied it, in place of the committing
    address, for a rule the seat recorded from a signer's revision request
    (``preference_marker.APPLIED_AS``), so the rule itself carries the mark."""
    subject = row["subject"]
    return {
        "id": row["proposal_id"],
        "text": row["text"],
        "sha256": row["text_sha256"],
        "instructed_by": row["instructed_by"],
        "applied_by": applied_as or applied_by,
        "at": stated_at or at,
        **{k: subject[k] for k in REACH_KEYS if k in subject},
        **({"replaces": list(replaces)} if replaces else {}),
        **({"refers_to": refers_to} if refers_to else {}),
    }


__all__ = [
    "MAX_ATTORNEY_CHARS",
    "MAX_KINDS",
    "MAX_SCOPE_CHARS",
    "REACH_KEYS",
    "SET_TYPES",
    "SET_TYPE_KINDS",
    "adjustment_for",
    "canon_subject",
    "firm_subject",
    "logged",
    "reach_of",
]
