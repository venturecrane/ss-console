"""The reach of a firm rule, as the broker carries it: shape only.

A firm rule about the firm's documents may name the document kinds it covers
and the attorney whose documents it covers (2026-11-06). WHICH kinds and whose
documents is the seat's question (``rule_reach_said``), re-checked by the intake
and the spec applier (overlay ``shared/wording_rules.py``). The broker cannot read the
seat's registry, so it checks only that the two fields are well formed and
carries them from the proposal row to the committed adjustment unchanged: what
the person confirmed is what is installed.

SET TYPES (2026-12-02). A discovery-response rule may name the served sets it
covers (``set_types``, the runner's ``drafting/set_types.py`` keys). Only SMD's
rule record step gives them; whether the sender meant those sets is SMD's to read in the
dry run.
"""

from __future__ import annotations

import re
from typing import Any

from .establishment_validation import EstablishmentValidationError, _require_class_slug, _require_property

try:
    from shared import wording_rules_store
except ImportError:  # the runner's copy of the same file (rule_said)
    from tasks import wording_rules_store  # type: ignore[no-redef]

_KIND = re.compile(r"\A[a-z0-9_]{1,40}\Z")
STATED, LEARNED = wording_rules_store.STATED, wording_rules_store.LEARNED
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


def _named(raw: dict[str, Any], reach: dict[str, Any], old: str, new: str, called: str) -> dict[str, str]:
    """``{old: ..., new: ...}`` as given, each one line; ``old`` too when only ``new`` is."""
    out: dict[str, str] = {}
    for key in (old, new):
        said = raw.get(key)
        if said is None:
            continue
        if not isinstance(said, str) or not said.strip() or len(said) > MAX_ATTORNEY_CHARS or set("\r\n") & set(said):
            raise EstablishmentValidationError(
                f"subject.{key} must be one line naming the {called if key == old else key}"
            )
        if "doc_kinds" not in reach:
            raise EstablishmentValidationError(f"subject.{key} needs subject.doc_kinds beside it")
        out[key] = " ".join(said.split())
    return {old: out[new], **out} if new in out else out


def reach_of(subject_raw: dict[str, Any]) -> dict[str, Any]:
    """``{doc_kinds?, attorney?, person?, reader?, matter?, subject?, set_types?}`` from a
    proposal's subject, each only when given. A new key never goes without the old
    one beside it: a reader a release behind reads only the old one, and would
    take the rule as everybody's (``shared/wording_rules_store.py``)."""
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
    out |= _named(subject_raw, out, "attorney", "person", "attorney")
    reader = subject_raw.get("reader")
    if reader is not None:
        if not isinstance(reader, str) or not _KIND.match(reader):
            raise EstablishmentValidationError("subject.reader must be one reader slug")
        if "doc_kinds" not in out:
            raise EstablishmentValidationError("subject.reader needs subject.doc_kinds beside it")
        out["reader"] = reader
    out |= _named(subject_raw, out, "matter", "subject", "matter")
    if subject_raw.get("set_types") is not None:
        out["set_types"] = _set_types(subject_raw["set_types"], out.get("doc_kinds"))
    return out


def firm_subject(subject_raw: dict[str, Any]) -> dict[str, Any]:
    """A firm rule's subject: its class and property, and its reach when given."""
    reach = reach_of(subject_raw)
    out = {
        "output_class": _require_class_slug(subject_raw.get("output_class")),
        "property": _require_property(subject_raw.get("property")),
        **reach,
    }
    alone = {"doc_kinds": [wording_rules_store.OPERATOR_EMAILS]}
    if alone["doc_kinds"][0] in reach.get("doc_kinds", ()) and (reach != alone or out["property"] != "voice"):
        raise EstablishmentValidationError("a rule for operator_emails is wording, for no document, attorney or reader")
    return out


#: The reach fields an adjustment carries from its row's subject.
REACH_KEYS = ("doc_kinds", "attorney", "person", "reader", "matter", "subject", "set_types")


def canon_subject(subject: Any) -> dict[str, Any]:
    """A subject as two are compared: its document kinds and set types in sorted order, and whose it is and
    the piece of work it is for by one name each, so a record kept before ``person`` and ``subject`` is the
    same as one that has them."""
    if not isinstance(subject, dict):
        return {}
    from .rule_reach_said import owner  # at call time: it reads this file's readers

    one = {"attorney": owner(subject), "matter": wording_rules_store.subject_of(subject)}
    rest = {k: v for k, v in subject.items() if k not in ("attorney", "person", "matter", "subject")}
    rest |= {k: v for k, v in one.items() if v}
    return {**rest, **{k: sorted(subject[k]) for k in ("doc_kinds", "set_types") if subject.get(k)}}


def adjustment_for(
    row: dict[str, Any],
    applied_by: str,
    at: str,
    *,
    stated_at: str = "",
    replaces: list[str] | tuple[str, ...] = (),
    refers_to: str = "",
    applied_as: str = "",
    how: str = "",
    proof: list[str] | tuple[str, ...] = (),
    evidence: list[dict[str, str]] | tuple[dict[str, str], ...] = (),
) -> dict[str, Any]:
    """The committed adjustment for a confirmed rule row. The reach the person was
    shown and confirmed is carried from the row unchanged; absent on a rule without.

    SMD's rule record step adds three (2026-12-02): ``stated_at``, the email's received
    time, is the adjustment's ``at`` (the ordering key the store keeps), and an
    empty one leaves ``at`` (now), since an empty ``at`` refuses the whole spec
    document; ``replaces``, the installed rules this one takes the place of,
    which the root intake re-checks before dropping any; ``refers_to``, the
    words of the email a rule's text opens with before its last piece, so the root
    can compare that piece with a bare one it replaces. ``applied_as`` (2026-12-22):
    what the installed rule says applied it, in place of the committing
    address, for a rule the seat recorded from a signer's revision request
    (``preference_marker.APPLIED_AS``), so the rule itself carries the mark.
    ``proof``, ``how`` and ``evidence`` (2026-12-30): the person's own words for
    it, whether it was learned rather than stated, and where it was learned."""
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
        **({"how": how} if how == LEARNED else {}),
        **({"proof": list(proof)} if proof else {}),
        **({"evidence": list(evidence)} if evidence else {}),
    }


__all__ = [
    "LEARNED",
    "MAX_ATTORNEY_CHARS",
    "MAX_KINDS",
    "REACH_KEYS",
    "SET_TYPES",
    "SET_TYPE_KINDS",
    "STATED",
    "adjustment_for",
    "canon_subject",
    "firm_subject",
    "reach_of",
]
