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
UNREADABLE_NOTE = (
    "The title is as the draft wrote it: the firm's title form could not be read, "
    "so code did not set it. Check it against the firm's filed form."
)
LEFT_NOTE = (
    "The title is as the draft wrote it: code could not fill the firm's title form from the served set "
    "(a party line without its role, or no title line in the draft). Check it against the firm's filed form."
)
#: A title's state in ``response_owned.RECORD`` -> what the attorney is told; "set" says nothing.
NOTES = {"no_form": NO_FORM_NOTE, "unreadable": UNREADABLE_NOTE, "left": LEFT_NOTE}
_FILED_FORM = re.compile(r"(?i)\bfiled\s+form\b")
#: The job-level file a run leaves when the firm's title form could not be read;
#: the daemon pages SMD from it after the child (``alert_unreadable``).
UNREADABLE_FILE = "title-form-unreadable.json"
#: The page's code. The closed proof vocabulary (``proof/gate.py``) has no code
#: of its own for a firm's title form; this is a firm-authored input that is
#: present and not to be believed, as an unusable rule store is.
UNREADABLE_CODE = "rule_store_unusable"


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


def form_state(skeleton: str) -> tuple[str, str | None]:
    """("ok", the form), ("none", None) when the skeleton names no filed form,
    or ("unreadable", None) when it names one this module cannot read."""
    form = title_form(skeleton)
    if form:
        return "ok", form
    return ("unreadable" if _FILED_FORM.search(skeleton or "") else "none"), None


def alert_unreadable(lane: Any, job_id: str) -> None:
    """After the child runs: SMD paged once when the run could not read the
    firm's title form (the attorney is told in the notes, the firm nothing more)."""
    import json

    from ..proof import watch

    p = lane.job_dir(job_id) / "data" / UNREADABLE_FILE
    if not p.is_file():
        return
    try:
        why = str(json.loads(p.read_text(encoding="utf-8")).get("why") or "")
    except (OSError, ValueError, AttributeError):
        why = ""
    detail = f"job {job_id}: the firm's response title form could not be read" + (f": {why}" if why else "")
    if watch.alert(lane, job_id, UNREADABLE_CODE, detail[:400]):
        p.replace(p.with_name(UNREADABLE_FILE + ".alerted"))


def title_line(lines: list[str], cut: int) -> int | None:
    """The head's title line, or None."""
    return next((i for i in range(cut) if _TITLE.search(lines[i]) and not _ITEM_HEAD.match(lines[i])), None)


def court_line(lines: list[str], cut: int) -> int | None:
    """The head's one court line (outside the caption table), or None."""
    found = [i for i in range(cut) if _COURT_LINE.search(lines[i]) and "|" not in lines[i]]
    return found[0] if len(found) == 1 else None


def caption_row_owned(line: str, done: list[str]) -> bool | None:
    """None for a line carrying no caption value; else whether code wrote every
    caption value on it (``put_caption``'s keys)."""
    case, parties = bool(_CASE_NO.search(line)), bool(re.search(r"\svs?\.\s", line))
    if not case and not parties:
        return None
    return (not case or "case_number" in done) and (not parties or "parties" in done)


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


def id_key(line: str) -> str | None:
    """An identification line's key (``propounding_party``, ``responding_party``,
    ``set_number``), or None."""
    m = firm_frame.ID_LINE.search(line)
    if not m:
        return None
    return f"{m.group(1).lower()}_party" if m.group(1) else "set_number"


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
        key = id_key(ln)
        if not m or key is None:
            continue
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
