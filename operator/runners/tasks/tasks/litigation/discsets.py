"""`discsets`: every written discovery set in a case, both directions, each
with the date it was served, its response due date and the basis that date
was worked out on, and the date responses were served. $0.

The firm's second markup (2026-12-03). One row per set:

``direction``
    ``received``: served on the firm's client, whose responses are owed;
    ``propounded``: the firm served it, the other party's responses are owed;
    "" for a Discovery Details row no set on the papers matches.
``kind``, ``set``, ``party``
    The kind (Interrogatories, Document Production, Requests for Admission),
    the set as named, and the other party (who served it on the client, or who
    it was served on; a screen row's Party as the firm entered it).
``served``
    The read's cited date served (``papers``); else a date in the set's own
    file name, the firm's "- 11-17-2026" suffix (``file name``); else the
    screen's Issued or Requested (``Discovery Details``); else a date in the
    name of another file on the matter that names the same set.
``due`` (and ``due.basis``: ``{served, method, rule}``)
    The firm's Discovery Details entry for the set when there is one: tagged
    ``Discovery Details``, or ``computed`` when SMD wrote it (``dd_owner``).
    Otherwise the date served + 30 days, + the method's days, rolled to the
    next court day (``respdue``). It takes the weaker tag of its inputs:
    ``papers`` only when the date served was read from the papers and the
    set's proof of service names the method; else ``computed``.
``responses_served``
    The screen's Answered; else, for a set served on the client, the read's
    cited date; else a date in the name of the responses' own file.

Matching a screen row to a set: the same kind and set number; between two
such sets, the one whose party the row's Party names. A row that matches no
set, or more than one, stands as its own row: no date is borrowed across sets.

Every set is listed, however old, and whether or not responses are in: the
list shows the case's discovery, and ``responses_served`` says which are done.
Every value is ``{date, tag, source: {name}}``; no date prints "Not in file".
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import dd_owner, depos, discdetails as dd, respdue as rd

RECEIVED, PROPOUNDED = "received", "propounded"
NONE: dict[str, Any] = {"date": None, "tag": None, "source": None}
_RESPONSE = re.compile(r"(?i)\brespon")
_DD_RULE = {
    dd_owner.FIRM: "the firm's entry on Discovery Details",
    dd_owner.OPERATOR: "SMD's entry on Discovery Details",
}


def _v(date: str | None, tag: str, name: str) -> dict[str, Any]:
    return {"date": date, "tag": tag, "source": {"name": name}} if date else dict(NONE)


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in depos.words_of([text])}


def _sets(m: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for direction, key, party in (
        (RECEIVED, "discovery_served_on_client", "served_by"),
        (PROPOUNDED, "discovery_propounded", "served_on"),
    ):
        for r in m.get(key) or []:
            name = str(r.get("set") or "")
            out.append(
                {"direction": direction, "kind": rd.kind_of(name), "no": rd.set_no(name), "set": name,
                 "party": str(r.get(party) or ""), "read": r}
            )  # fmt: skip
    for s in out:  # sets sharing this one's kind and number: a bare responses file fits only one
        s["twins"] = sum(1 for o in out if (o["kind"], o["no"]) == (s["kind"], s["no"]))
    return out


def _match(sets: list[dict[str, Any]], rows: list[dict[str, Any]]) -> tuple[dict[int, dict[str, Any]], list]:
    """({index of a set: its screen row}, the screen rows no one set matches)."""
    got: dict[int, dict[str, Any]] = {}
    loose = []
    for r in rows:
        if r.get("tab") not in rd.KINDS:
            continue
        no = rd.set_no(str(r.get("description") or ""))
        cands = [i for i, s in enumerate(sets) if s["kind"] == r["tab"] and s["no"] == no and i not in got]
        if len(cands) > 1:
            pw = _words(str(r.get("party") or ""))
            cands = [i for i in cands if depos.same_name(pw, _words(sets[i]["party"]))]
        if len(cands) == 1:
            got[cands[0]] = r
        else:
            loose.append(r)
    return got, loose


def _named_set(name: str, kind: str | None, no: int | None) -> bool:
    return bool(kind) and rd.kind_of(name) == kind and rd.set_no(name) == no


def _served(s: dict[str, Any], row: dict[str, Any] | None, files: list[dict[str, Any]]) -> dict[str, Any]:
    r = s["read"]
    src = r.get("source") or {}
    read = dd.to_iso(r.get("date"))
    if read and src:
        return _v(read, rd.TAG_PAPERS, str(src.get("name") or ""))
    if rd.name_date(str(src.get("name") or "")):
        return _v(rd.name_date(str(src["name"])), rd.TAG_FILE_NAME, str(src["name"]))
    issued = dd.to_iso((row or {}).get("issued") or (row or {}).get("requested"))
    if issued:
        return _v(issued, dd.SCREEN, dd.SCREEN)
    for f in files:
        n = str(f.get("name") or "")
        if not f.get("deleted") and not _RESPONSE.search(n) and _named_set(n, s["kind"], s["no"]) and rd.name_date(n):
            return _v(rd.name_date(n), rd.TAG_FILE_NAME, n)
    return dict(NONE)


def _due(
    row: dict[str, Any] | None, served: dict[str, Any], method: str | None, src_name: str, place: str = rd.PLACE_CA,
    ours: bool = True,
) -> dict[str, Any]:  # fmt: skip
    """The set's due date. A worked-out date is only as good as its weaker
    input: ``papers`` only when both the date served and the method were read
    from the set's own papers; a date served from a file name or the screen
    makes it ``computed``."""
    on = served["date"]
    computed, rule = rd.due_from_service(dt.date.fromisoformat(on), method, place, ours) if on else (None, "")
    proposal = computed.isoformat() if computed else None
    basis = {"served": on, "method": method, "rule": rule}
    screen = dd.to_iso((row or {}).get("due"))
    who = dd_owner.owner(row or {})
    if screen and ours and on and who == dd_owner.OPERATOR:
        # SMD's own entry, worked out before the electronic-service days ended: the earlier date replaces it.
        other = rd.other_reading(dt.date.fromisoformat(on), method, ours)
        screen = None if other and screen == other.isoformat() else screen
    if screen:
        tag = rd.TAG_COMPUTED if who == dd_owner.OPERATOR else dd.SCREEN
        # The screen's date names the date served only when it is the one worked out from it.
        if screen != proposal:
            basis = {**basis, "served": None, "method": None}
        return {**_v(screen, tag, dd.SCREEN), "basis": {**basis, "rule": _DD_RULE[who]}}
    if not proposal:
        return {**NONE, "basis": basis}
    tag = rd.TAG_PAPERS if method and served["tag"] == rd.TAG_PAPERS else rd.TAG_COMPUTED
    return {**_v(proposal, tag, src_name or served["source"]["name"]), "basis": basis}


def _responder_words(m: dict[str, Any], s: dict[str, Any]) -> set[str]:
    """Words a file name uses for whoever answers this set."""
    sides = depos.names(m)
    ours = depos.DEFENDANTS if m.get("firm_role") == "defense" else depos.PLAINTIFF
    if s["direction"] == RECEIVED:
        return {w.rstrip("s") for w in sides[ours]} | {ours.rstrip("s")}
    theirs = depos.PLAINTIFF if ours == depos.DEFENDANTS else depos.DEFENDANTS
    return _words(s["party"]) | {theirs.rstrip("s")}


def _response_file(m: dict[str, Any], s: dict[str, Any], files: list[dict[str, Any]]) -> dict[str, Any]:
    """A date in the name of this set's responses; one only when the name says
    whose responses they are, or no other set could own them."""
    hits = []
    for f in files:
        n = str(f.get("name") or "")
        hit = _RESPONSE.search(n)
        if f.get("deleted") or not hit or not _named_set(n, s["kind"], s["no"]) or not rd.name_date(n):
            continue
        lead = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", n[: hit.start()].lower())}
        hits.append((bool(lead & _responder_words(m, s)), bool(lead), n))
    named = [n for ok, _l, n in hits if ok]
    bare = [n for _ok, lead, n in hits if not lead]
    pick = named[-1] if named else (bare[-1] if len(bare) == 1 and s["twins"] == 1 else None)
    return _v(rd.name_date(pick), rd.TAG_FILE_NAME, pick) if pick else dict(NONE)


def _responses(m: dict[str, Any], s: dict[str, Any], row: dict[str, Any] | None, files: list) -> dict[str, Any]:
    answered = dd.to_iso((row or {}).get("answered"))
    if answered:
        return _v(answered, dd.SCREEN, dd.SCREEN)
    rs = s["read"].get("responses_served") or {}
    rdate, rsrc = dd.to_iso(rs.get("date")), rs.get("source") or {}
    if s["direction"] == RECEIVED and rs.get("value") == "yes" and rdate and rsrc:
        return _v(rdate, rd.TAG_PAPERS, str(rsrc.get("name") or ""))
    return _response_file(m, s, files)


def _set_row(
    m: dict[str, Any], s: dict[str, Any], row: dict[str, Any] | None, files: list, text_of: rd.TextOf
) -> dict[str, Any]:
    src = s["read"].get("source") or {}
    text = text_of(str(m.get("matter_id")), str(src.get("file_id"))) if src else None
    served = _served(s, row, files)
    return {
        "direction": s["direction"],
        "kind": s["kind"] or "",
        "set": s["set"],
        "party": s["party"],
        "served": served,
        "due": _due(
            row, served, rd.method_in(text), str(src.get("name") or ""), rd.mail_place(text), s["direction"] == RECEIVED
        ),  # fmt: skip
        "responses_served": _responses(m, s, row, files),
    }


def _screen_row(r: dict[str, Any]) -> dict[str, Any]:
    served = _v(dd.to_iso(r.get("issued") or r.get("requested")), dd.SCREEN, dd.SCREEN)
    return {
        "direction": "",
        "kind": r["tab"],
        "set": str(r.get("description") or ""),
        "party": str(r.get("party") or ""),
        "served": served,
        "due": _due(r, served, None, dd.SCREEN),
        "responses_served": _v(dd.to_iso(r.get("answered")), dd.SCREEN, dd.SCREEN),
    }


def discovery(
    m: dict[str, Any], details: list[dict[str, Any]] | None, files: list[dict[str, Any]], text_of: rd.TextOf
) -> dict[str, Any]:
    """One matter: ``{details_read, rows}``, rows by due date (no due last).
    ``details`` None: the screen was not read for this matter."""
    sets = _sets(m)
    got, loose = _match(sets, details or [])
    rows = [_set_row(m, s, got.get(i), files, text_of) for i, s in enumerate(sets)]
    rows += [_screen_row(r) for r in loose]
    rows.sort(key=lambda r: (r["due"]["date"] or "9999", r["kind"], r["set"], r["direction"]))
    return {"details_read": details is not None, "rows": rows}
