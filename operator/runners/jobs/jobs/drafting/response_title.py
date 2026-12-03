"""The words of a response's head: the firm's title, the parties with their
roles, the set number (``response_head`` renders the head from them).

WHY (2026-11-30, an arbitration matter). The model composed the whole response
paper from the skeleton, then the audit and the repair guard read the firm's
own text as the model's claims: the drafter copied the served set's title
instead of the firm's filed title form, and a repair that printed the firm's
attorney block was refused for "adding" its bar number. None of these lines is
the model's to write. Each is built here from what the job already holds:

* the TITLE from the firm's title form. The form is the firm's own words in the
  response skeleton (engagements #363): the title slot's FILL reads "the
  response title in the firm's filed form: <OUR PARTY ROLE>'S RESPONSES TO
  <PROPOUNDING PARTY ROLE>'S <ORDINAL> SET OF <KIND ...>, for example ...".
  ``title_form`` reads the pattern between "filed form:" and the example. A
  skeleton with no such slot, or a place this module does not know, is a firm
  with no title form: the draft's title stays and the attorney is told;
* the roles from the served set's own party lines ("Plaintiff JANE DOE",
  "Claimant ..."): an arbitration has claimants and respondents and no court,
  and nothing here needs a court;
* the parties made whole (``with_parties``) and the set number in words.

``response_head`` prints these into the firm's own head form. Nothing here
edits a drafted line: three rounds of rewriting the model's head with patterns
(2026-12-02) left title fragments, an unclosed bold mark and two titles, so the
head is now rendered whole and the model's is discarded by structure.
"""

from __future__ import annotations

import re
from typing import Any

from . import firm_frame

_FORM = re.compile(r"(?is)filed\s+form:\s*(?P<f>[^|`{}]+?)(?=,\s*for\s+example|\s*;|\s*\||`|\}\})")
_PLACE = re.compile(r"<([^<>]+)>")
_ROLE_WORD = re.compile(
    r"(?i)^\s*(cross[- ]complainants?|cross[- ]defendants?|plaintiffs?|defendants?|claimants?|respondents?|petitioners?)\b"
)
ORDINALS = (
    "FIRST SECOND THIRD FOURTH FIFTH SIXTH SEVENTH EIGHTH NINTH TENTH ELEVENTH TWELFTH THIRTEENTH FOURTEENTH "
    "FIFTEENTH SIXTEENTH SEVENTEENTH EIGHTEENTH NINETEENTH TWENTIETH"
).split()
WORDS = (
    "One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen Seventeen "
    "Eighteen Nineteen Twenty"
).split()
KINDS = {
    "special_interrogatories": "SPECIAL INTERROGATORIES",
    "requests_for_production": "REQUESTS FOR PRODUCTION",
    "form_interrogatories": "FORM INTERROGATORIES",
    "requests_for_admission": "REQUESTS FOR ADMISSION",
}
NO_FORM_NOTE = (
    "The caption and title are as the draft wrote them: the firm has no caption form on file for responses, "
    "so code did not set them. Check them against the firm's filed form."
)


def title_form(skeleton: str) -> str | None:
    """The firm's title pattern from the response skeleton, or None."""
    m = _FORM.search(skeleton or "")
    if not m:
        return None
    form = " ".join(m.group("f").split()).strip(" ,.")
    places = _PLACE.findall(form)
    if not places or any(_place(p) is None for p in places):
        return None
    return form


def _place(p: str) -> str | None:
    u = p.upper()
    if "PROPOUNDING" in u or "ASKING" in u:
        return "theirs"
    if "OUR" in u.split() or "RESPONDING" in u:
        return "ours"
    if "ORDINAL" in u:
        return "ordinal"
    if "/" in u or "INTERROGATOR" in u or "REQUEST" in u:
        return "kind"
    if "NUMBER" in u:
        return "number"
    return None


def role(party: str) -> str:
    """A served party line's role word, upper case ("PLAINTIFF"), or ""."""
    m = _ROLE_WORD.match(party or "")
    return " ".join(m.group(1).upper().replace("-", " ").split()).replace("CROSS ", "CROSS-") if m else ""


#: A caption side's role word in a court, and in an arbitration.
_SIDE_ROLE = {"plaintiffs": ("Plaintiff", "Claimant"), "defendants": ("Defendant", "Respondent")}
_OTHER_SIDE = {"plaintiffs": "defendants", "defendants": "plaintiffs"}


def _caption_names(cap: dict[str, Any], side: str) -> list[str]:
    fields = (cap or {}).get("fields") or {}
    return [" ".join(str(v.get("value") or "").split()) for v in fields.get(side) or [] if isinstance(v, dict)]


def _side_of(name: str, cap: dict[str, Any]) -> str:
    """The one caption side ("plaintiffs" or "defendants") that prints
    ``name``; "" when no side or both do."""
    from . import parties

    bare = firm_frame.name_of(name)
    hit = [s for s in _SIDE_ROLE if bare and any(parties.same(bare, n) for n in _caption_names(cap, s))]
    return hit[0] if len(hit) == 1 else ""


def _forum(served: Any, cap: dict[str, Any]) -> int | None:
    """1 for an arbitration, 0 for a court, None when neither the caption nor
    the served set says: an arbitral forum in the court line, or Claimant or
    Respondent named in the papers; a court in the court line, or Plaintiff or
    Defendant named in the papers. Both said, or neither, is None."""
    fields = cap.get("fields") or {}
    court = _value(fields, "court_name")
    said = "\n".join(
        [str(served.request_text or ""), str(served.responding_party or ""), str(served.propounding_party or "")]
        + [_value(fields, k) for k in fields if isinstance(fields.get(k), dict)]
    )
    named = firm_frame.named_roles(said)
    arb = bool(re.search(r"(?i)arbitrat", court)) or bool(named & {"CLAIMANT", "RESPONDENT"})
    law = bool(re.search(r"(?i)\bcourt\b", court)) or bool(named & {"PLAINTIFF", "DEFENDANT"})
    return None if arb == law else int(arb)


def with_parties(served: Any, cap: dict[str, Any] | None, facts: dict[str, Any] | None) -> Any:
    """``served`` with each party line whole: a party the served set left empty
    taken from its own identification block, else the caption's one party on
    that side; a bare name given the role of the caption side that prints it,
    in the forum's words (Plaintiff/Defendant, Claimant/Respondent). A line
    that names a role anywhere ("JANE DOE, Plaintiff") is kept; a name the
    caption does not place, or a forum nothing names, stays bare: a role is
    never guessed.

    WHY (2026-12-02): a served read that gave a bare name ("JANE DOE") left
    ``title`` no role to fill (2 of 2 form jobs), and a set with no party wrote
    no identification row, title or caption by code, so the model's text stood.
    A side still empty after this stops the unit (``response_owned.for_unit``)."""
    import dataclasses

    from . import parties

    cap, facts = cap or {}, facts or {}
    own, _end = firm_frame.identification(str(served.request_text or "").splitlines())
    forum = _forum(served, cap)
    ours = parties.named_client_side(cap, facts)
    out: dict[str, str] = {}
    for key, is_ours in (("responding_party", True), ("propounding_party", False)):
        value = " ".join(str(getattr(served, key) or "").split()) or own.get(key, "")
        side = ours if is_ours else _OTHER_SIDE.get(ours, "")
        if not value and side and len(_caption_names(cap, side)) == 1:
            value = _caption_names(cap, side)[0]
        at = _side_of(value, cap) if value and forum is not None and not firm_frame.named_roles(value) else ""
        out[key] = f"{_SIDE_ROLE[at][forum]} {value}" if at and forum is not None else value
    if all(out[k] == getattr(served, k) for k in out):
        return served
    return dataclasses.replace(served, **out)


def _possessive(word: str) -> str:
    return word + ("'" if word.endswith("S") else "'S")


def title(form: str, served: Any) -> str | None:
    """The title the form words for ``served`` (a ``served.ServedSet``), or
    None when a place cannot be filled from it (a role not on the party line)."""
    ours, theirs = role(served.responding_party), role(served.propounding_party)
    n = int(served.set_number or 0)
    values = {
        "ours": ours,
        "theirs": theirs,
        "ordinal": ORDINALS[n - 1] if 0 < n <= len(ORDINALS) else "",
        "kind": KINDS.get(served.set_type, ""),
        "number": WORDS[n - 1].upper() if 0 < n <= len(WORDS) else "",
    }
    out = form
    for p in _PLACE.findall(form):
        v = values[_place(p) or ""]
        if not v:
            return None
        if _place(p) in ("ours", "theirs"):
            out = re.sub(rf"<{re.escape(p)}>['’]S\b", _possessive(v), out)
        out = out.replace(f"<{p}>", v)
    return " ".join(out.split())


def missing(form: str, served: Any) -> list[str]:
    """What ``served`` lacks for the title ``form`` words: [] when ``title`` fills it."""
    want = {_place(p) for p in _PLACE.findall(form)}
    n = int(served.set_number or 0)
    out = [
        ("ours", not role(served.responding_party), "the responding party's role"),
        ("theirs", not role(served.propounding_party), "the propounding party's role"),
        ("ordinal", not 0 < n <= len(ORDINALS), "the set number"),
        ("number", not 0 < n <= len(WORDS), "the set number"),
        ("kind", served.set_type not in KINDS, "the kind of set"),
    ]
    return list(dict.fromkeys(words for place, bad, words in out if place in want and bad))


def set_words(n: int) -> str:
    return WORDS[n - 1] if 0 < n <= len(WORDS) else str(n)


def _value(fields: dict[str, Any], key: str) -> str:
    v = (fields or {}).get(key)
    return " ".join(str(v.get("value") or "").split()) if isinstance(v, dict) else ""


__all__ = [
    "NO_FORM_NOTE",
    "missing",
    "role",
    "set_words",
    "title",
    "title_form",
]
