"""A response's head, written by code: the firm's title, the caption and the
identification block (``response_owned`` places them; this module words them).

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
* the IDENTIFICATION BLOCK from ``served.json``: the parties as served and the
  set number in words ("One");
* the CAPTION from ``caption.json`` (#4268: the court's paper, else the served
  set's own caption): the case number, the court line when the paper names one
  court line, and the parties when each side has exactly one. What the caption
  does not carry is left as drafted and recorded, never required.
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
#: The title line of a response: it names "RESPONSE(S) TO" and is not an item's heading.
_TITLE = re.compile(r"(?i)\bRESPONSES?\s+TO\b")
_ITEM_HEAD = re.compile(r"(?i)^[\W_]*RESPONSES?\s+TO\b.*\bNO\.?\s*\d")
_CASE_NO = re.compile(r"(?i)(?P<pre>\bCase\s+No\.?\s*:?\s*)(?P<v>[^|\n]*?)(?P<post>\s*\**\s*(?:\||$))")
_COURT_LINE = re.compile(r"(?i)\bcourt\b")
_PARTIES = re.compile(
    r"^(?P<l>.+?),\s*(?P<lr>[A-Za-z()'’ ]{3,30}?),?\s+vs?\.\s+(?P<r>.+?),\s*(?P<rr>[A-Za-z()'’ ]{3,30}?)\s*\.?\s*$"
)
NO_FORM_NOTE = (
    "The title is as the draft wrote it: the firm has no title form on file for responses, "
    "so code did not set it. Check it against the firm's filed form."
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


def _side_of(name: str, cap: dict[str, Any], facts: dict[str, Any], ours: bool) -> str:
    """The caption side ("plaintiffs" or "defendants") that prints ``name``;
    failing that, our client's side (``ours``) or the other one; "" when the
    caption says neither."""
    from . import parties

    bare = firm_frame.name_of(name)
    hit = [s for s in _SIDE_ROLE if bare and any(parties.same(bare, n) for n in _caption_names(cap, s))]
    if len(hit) == 1:
        return hit[0]
    ours_side = parties.client_side(cap or {}, facts or {})
    return ours_side if ours else _OTHER_SIDE.get(ours_side, "")


def with_parties(served: Any, cap: dict[str, Any] | None, facts: dict[str, Any] | None) -> Any:
    """``served`` with each party line whole: a party the served set left empty
    taken from its own identification block, else the caption's one party on
    that side; a bare name given the role of the caption side that prints it.

    WHY (2026-12-02): a served read that gave a bare name ("JANE DOE") left
    ``title`` no role to fill (2 of 2 form jobs), and a set with no party wrote
    no identification row, title or caption by code, so the model's text stood.
    A side still empty after this stops the unit (``response_owned.for_unit``)."""
    import dataclasses

    from . import parties

    cap, facts = cap or {}, facts or {}
    own, _end = firm_frame.identification(str(served.request_text or "").splitlines())
    arbitration = bool(re.search(r"(?i)arbitrat", _value(cap.get("fields") or {}, "court_name")))
    ours = parties.client_side(cap, facts)
    out: dict[str, str] = {}
    for key, is_ours in (("responding_party", True), ("propounding_party", False)):
        value = " ".join(str(getattr(served, key) or "").split()) or own.get(key, "")
        side = ours if is_ours else _OTHER_SIDE.get(ours, "")
        if not value and side and len(_caption_names(cap, side)) == 1:
            value = _caption_names(cap, side)[0]
        if value and not role(value):
            at = _side_of(value, cap, facts, is_ours)
            value = f"{_SIDE_ROLE[at][int(arbitration)]} {value}" if at else value
        out[key] = value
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


def set_words(n: int) -> str:
    return WORDS[n - 1] if 0 < n <= len(WORDS) else str(n)


def _core(cell: str) -> tuple[str, str, str]:
    """(leading marks, the words, trailing marks) of a cell or a line."""
    m = re.match(r"^(\s*[*_`]*\s*)(.*?)(\s*[*_`]*\s*)$", cell)
    return (m.group(1), m.group(2), m.group(3)) if m else ("", cell, "")


def put_title(lines: list[str], cut: int, new: str) -> bool:
    """The first title line above ``cut`` set to ``new``; False when there is none."""
    for i in range(cut):
        ln = lines[i]
        if not _TITLE.search(ln) or _ITEM_HEAD.match(ln):
            continue
        cells = ln.split("|")
        for k, c in enumerate(cells):
            if _TITLE.search(c):
                a, _w, b = _core(c)
                cells[k] = f"{a}{new}{b}"
                lines[i] = "|".join(cells)
                return True
    return False


def put_identification(lines: list[str], served: Any) -> list[str]:
    """The identification block's values as ``served.json`` states them; the keys set."""
    want = {
        "propounding_party": served.propounding_party,
        "responding_party": served.responding_party,
        "set_number": set_words(int(served.set_number)) if served.set_number else "",
    }
    done: list[str] = []
    for i, ln in enumerate(lines):
        m = firm_frame.ID_LINE.search(ln)
        if not m:
            continue
        key = f"{m.group(1).lower()}_party" if m.group(1) else "set_number"
        value = " ".join(str(want.get(key) or "").split())
        if not value or key in done:
            continue
        a, _w, b = _core(m.group(2))
        tail = ln[m.end(2) :]
        lines[i] = ln[: m.start(2)] + f"{a}{value}{b}" + (" " if tail.startswith("|") and not b else "") + tail
        done.append(key)
    return done


def _value(fields: dict[str, Any], key: str) -> str:
    v = (fields or {}).get(key)
    return " ".join(str(v.get("value") or "").split()) if isinstance(v, dict) else ""


def put_caption(lines: list[str], cut: int, fields: dict[str, Any]) -> list[str]:
    """The caption's case number, court line and parties as ``caption.json``
    read them, each only where the paper carries it; the keys set."""
    done: list[str] = []
    case = _value(fields, "case_number")
    court = _value(fields, "court_name")
    sides = [
        [" ".join(str(x.get("value") or "").split()) for x in fields.get(s) or [] if isinstance(x, dict)]
        for s in ("plaintiffs", "defendants")
    ]
    courts = [i for i in range(cut) if _COURT_LINE.search(lines[i]) and "|" not in lines[i]]
    if court and len(courts) == 1:
        a, _w, b = _core(lines[courts[0]])
        lines[courts[0]] = f"{a}{court}{b}"
        done.append("court_name")
    for i in range(cut):
        if case and "case_number" not in done:
            m = _CASE_NO.search(lines[i])
            if m:
                lines[i] = lines[i][: m.start("v")] + case + lines[i][m.end("v") :]
                done.append("case_number")
        if all(len(s) == 1 and s[0] for s in sides) and "parties" not in done and re.search(r"\svs?\.\s", lines[i]):
            cells = lines[i].split("|")
            for k, c in enumerate(cells):
                a, w, b = _core(c)
                m = _PARTIES.match(w)
                if m:
                    cells[k] = f"{a}{sides[0][0]}, {m.group('lr')}, v. {sides[1][0]}, {m.group('rr')}.{b}"
                    lines[i] = "|".join(cells)
                    done.append("parties")
                    break
    return done


__all__ = ["NO_FORM_NOTE", "put_caption", "put_identification", "put_title", "role", "set_words", "title", "title_form"]
