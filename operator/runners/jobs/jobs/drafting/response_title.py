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

A firm whose response skeleton carries a head form (``response_head``) has its
head rendered whole from these words, and the model's head is discarded; the
``put_*`` edits below are for a firm with no head form, so its responses keep
every line code set before head forms existed (2026-12-03 review).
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
#: Where the case number's value ends inside its cell: a line break ("<br>") or
#: a new bold run (" **"). What follows (a title the draft wrote below or beside
#: the case number) is the cell's and is kept: 2026-12-02, 6 of 16 replayed
#: renders lost that title when the whole rest of the cell was replaced.
_CASE_END = re.compile(r"<br\s*/?>|\s+\*\*")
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
    """The identification block's values as ``served.json`` states them, one
    row per key (a draft that repeats a row keeps the first); the keys set."""
    want = {
        "propounding_party": served.propounding_party,
        "responding_party": served.responding_party,
        "set_number": set_words(int(served.set_number)) if served.set_number else "",
    }
    done: list[str] = []
    repeats: list[int] = []
    for i, ln in enumerate(lines):
        m = firm_frame.ID_LINE.search(ln)
        if not m:
            continue
        key = f"{m.group(1).lower()}_party" if m.group(1) else "set_number"
        value = " ".join(str(want.get(key) or "").split())
        if not value:
            continue
        if key in done:  # one row per key: the served set names one party a side
            repeats.append(i)
            continue
        a, _w, b = _core(m.group(2))
        tail = ln[m.end(2) :]
        lines[i] = ln[: m.start(2)] + f"{a}{value}{b}" + (" " if tail.startswith("|") and not b else "") + tail
        done.append(key)
    for i in reversed(repeats):
        del lines[i]
    return done


def _value(fields: dict[str, Any], key: str) -> str:
    v = (fields or {}).get(key)
    return " ".join(str(v.get("value") or "").split()) if isinstance(v, dict) else ""


def _case_number_set(line: str, m: re.Match[str], case: str) -> list[str]:
    """``line`` with its case number set; what the draft wrote after it in the
    same cell (a title) kept, on a row of its own below, in the same column."""
    cut = _CASE_END.search(m.group("v"))
    if cut is None:
        return [line[: m.start("v")] + case + line[m.end("v") :]]
    after = m.start("v") + (cut.end() if cut.group(0).startswith("<") else cut.start())
    bar = m.group("post").endswith("|")
    rest = (line[after : m.end("v")] + m.group("post").rstrip("|")).strip()
    if not bar:
        return [line[: m.start("v")] + case, rest]
    cells = (line[: m.start("v")] + case + " " + line[m.end("post") - 1 :]).split("|")
    k = line[: m.start("v")].count("|")
    below = ["" if j in (0, len(cells) - 1) else " " for j in range(len(cells))]
    below[k] = f" {rest} "
    return ["|".join(cells), "|".join(below)]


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
                lines[i : i + 1] = _case_number_set(lines[i], m, case)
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


__all__ = [
    "NO_FORM_NOTE",
    "missing",
    "put_caption",
    "put_identification",
    "put_title",
    "role",
    "set_words",
    "title",
    "title_form",
]
