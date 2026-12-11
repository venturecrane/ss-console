"""`depos`: each case's depositions, one row per deponent by name, with the
deponent's role (plaintiff, defendant or witness) and Date Set, Date Taken and
Transcript In, each naming where it came from. $0.

The firm's markups (2026-12-03):

* Date Set and Date Taken come from the matter's deposition calendar entries
  (``courtdates.pull``, the same read the court dates use), leaving out the
  entries about a deposition that are not the deposition: its prep, its notice
  ("Notice of", "depo notice served", "NOD"; "noticed by" and "confirmed" are
  the deposition), its subpoena, a due or last-day reminder; and an entry
  cancelled, vacated, off calendar, or continued or rescheduled TO another
  day, which never sets either date ("continued from 10/5" is the deposition;
  on the screen only cancelled, vacated or off calendar clears a date). The next
  entry on or after today is the Date Set; the latest before today is the
  Date Taken. Tagged "calendar".
* The Discovery Details screen's Depositions tab (``discdetails.py``: Party,
  Deponent, Description, Date, Court Reporter, Notes) gives a Date Set or Date
  Taken the calendar does not have, tagged "Discovery Details"; and a
  transcript-received date written in its Notes wins Transcript In.
* Otherwise Transcript In is the saved date of a file on the matter named as
  that deponent's deposition transcript, saved on or after the Date Taken,
  tagged "file saved date".

Who is deposed is read from the words: the screen's Deponent, an entry's words
after "of" ("Depo of Gamma Example, noticed by Defendant"), a transcript's name.
Entries whose name words one holds all of the other's are one deponent
("Gamma" and "Gamma Example"; a shared surname alone is two people); a name
that fits two deponents ("Dr. Smith" beside Jane and Robert Smith) joins
neither and stands as its own row, its dates "Not in file", ``note`` saying
why. An entry naming no one, only a
side ("Depo of Plaintiff", "PMQ"), belongs to the one deponent of that role, or
stands as its own row named as written. The role: a word of a plaintiff's name
(the case name's left side), or the word "plaintiff", is the plaintiff; a
defendant's, "defendant" or "PMQ"/"PMK", a defendant; anyone else a witness.

Every value is ``{date, tag, source: {name}}``; one with no date is
``{date: None, tag: None, source: None}`` and prints "Not in file".
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import courtdates, discdetails as dd

TAG_CALENDAR = "calendar"
TAG_DETAILS = dd.SCREEN
TAG_SAVED = "file saved date"
PLAINTIFF, DEFENDANTS = "plaintiff", "defendants"
#: A deponent's role, as a row prints it.
ROLE_PLAINTIFF, ROLE_DEFENDANT, ROLE_WITNESS = "plaintiff", "defendant", "witness"
_ROLE_OF = {PLAINTIFF: ROLE_PLAINTIFF, DEFENDANTS: ROLE_DEFENDANT}
FIELDS = ("date_set", "date_taken", "transcript_in")
_DEPO = re.compile(r"(?i)\bdepo(s|sitions?)?\b")
#: An entry about a deposition that is not the deposition: its notice (the
#: paper: "Notice of Depo", "Depo notice served", "Send depo notice", a
#: re-notice, "NOD"), prep, subpoena, serving or sending, a due or last-day
#: reminder. "Noticed by Defendant" and "CONFIRMED" are the deposition itself.
_NOT_THE_DEPO = re.compile(
    r"(?i)\bprep\w*|\b(re-?)?notice\b|\bNOD\b|\bsubpoena\w*|\bSDT\b|\bdue\b|\blast\s+day\b|\bdeadline\b|"
    r"\breminder\b|\boutline\b|\bsummary\b|\bserved?\b|\bsend\b|\bobjection\w*"
)
#: A calendar entry for a deposition not happening on its date: cancelled,
#: vacated, off calendar, or moved TO another day. One moved FROM another day
#: ("continued from 10/5", "RESCHEDULED", "reset from") is the deposition.
_OFF = re.compile(r"(?i)\bcancel+\w*|\bvacat\w*|\boff[- ]calendar\b|\b(continued|resched\w*|reset)\s+(to|until)\b")
#: A Discovery Details row whose date is not a deposition: cancelled, vacated
#: or off calendar. "Continued from 10/5 by stipulation" keeps its date.
_OFF_SCREEN = re.compile(r"(?i)\bcancel+\w*|\bvacat\w*|\boff[- ]calendar\b")
_TRANSCRIPT = re.compile(r"(?i)\btranscripts?\b")
_EMAIL = re.compile(r"(?i)^\s*(re|fw|fwd)\s*:")
_SIDE_WORDS = {
    PLAINTIFF: re.compile(r"(?i)\b(plaintiffs?|pltfs?|ptf|plf)\b"),
    DEFENDANTS: re.compile(
        r"(?i)\b(defendants?|defts?|dfts?|defs?|pmq|pmk|person\s+most\s+(qualified|knowledgeable))\b"
    ),
}
_STOP = {
    "inc", "llc", "llp", "ltd", "corp", "corporation", "company", "the", "and", "dba", "doe", "does", "et", "al",
    "individually", "individual", "trust", "trustee", "estate", "of", "an", "a", "co", "city", "county", "state",
    "california", "department", "dept", "minor", "guardian", "litem", "ad", "by", "through", "his", "her", "their",
}  # fmt: skip
#: Words that are not a name: the side words, and the words a deposition entry is written in.
_NOT_A_NAME = _STOP | {
    "plaintiff", "plaintiffs", "pltf", "pltfs", "defendant", "defendants", "deft", "defts", "dft", "dfts", "defs",
    "pmq", "pmk", "person", "most", "qualified", "knowledgeable", "depo", "depos", "deposition", "depositions",
    "transcript", "transcripts", "copy", "final", "rough", "pdf", "video", "remote", "zoom", "cont", "continued",
}  # fmt: skip
_V = re.compile(r"(?i)\s+vs?\.?\s+")
_CLAUSE = re.compile(r"(?i)[,;(]|\s-\s|\b(?:noticed|by|re|for|with|taken|at)\b")
_NOTE_DATE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
    re.I,
)
NONE: dict[str, Any] = {"date": None, "tag": None, "source": None}
#: A row's note when its name fits more than one deponent.
AMBIGUOUS = "names more than one deponent"
_ORDER = {ROLE_PLAINTIFF: 0, ROLE_DEFENDANT: 1, ROLE_WITNESS: 2}


def words_of(names: list[str]) -> set[str]:
    out = set()
    for n in names:
        out |= {w for w in re.findall(r"[a-z]{3,}", n.lower()) if w not in _STOP}
    return out


def names(m: dict[str, Any]) -> dict[str, set[str]]:
    """The words that name each side: the case name's two sides, and each
    defendant on the list."""
    case = str(m.get("case_name") or m.get("title") or "")
    # A title with no "v." is the firm's own name for the file: its client's
    # name on a plaintiff's file, so the plaintiff's words.
    alone = case if m.get("firm_role") != "defense" else ""
    left, right = (_V.split(case, maxsplit=1) + [""])[:2] if _V.search(case) else (alone, "")
    defs = [str(d.get("name") or "") for d in m.get("defendants") or []]
    p, d = words_of([left]), words_of([right, *defs])
    return {PLAINTIFF: p - d, DEFENDANTS: d - p}


def _deponent_text(text: str) -> str:
    """Who an entry names as deposed: its words after "of", up to the next clause."""
    tail = re.split(r"(?i)\bof\b", text, maxsplit=1)
    return _CLAUSE.split(tail[1], maxsplit=1)[0] if len(tail) == 2 else ""


def side_of(text: str, words: dict[str, set[str]]) -> str | None:
    """The one side ``text`` names. A deposition "of" someone is read from the
    words after "of" first ("Depo of Plaintiff, noticed by Defendant")."""
    deponent = _deponent_text(text)
    for t in ([deponent] if deponent.strip() else []) + [text]:
        toks = set(re.findall(r"[a-z]{3,}", t.lower()))
        hit = {s for s in (PLAINTIFF, DEFENDANTS) if _SIDE_WORDS[s].search(t) or toks & words[s]}
        if len(hit) == 1:
            return hit.pop()
        if hit:
            return None
    return None


def same_name(a: set[str] | frozenset[str], b: set[str] | frozenset[str]) -> bool:
    """Two names are one person when one's words are all in the other's
    ("Gamma" and "Gamma Example"); a shared surname alone is not enough
    ("Gamma Example" and "Delta Example")."""
    return bool(a and b) and (a <= b or b <= a)


def _name_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _NOT_A_NAME}


def _clean_name(text: str) -> str:
    """The deponent's name as written, without the deposition's own words."""
    t = _DEPO.sub(" ", _TRANSCRIPT.sub(" ", re.sub(r"\.\w{2,4}$", "", text)))
    t = re.sub(r"(?i)^\s*(of|the)\b", " ", t)
    t = re.sub(r"(?i)^\s*(plaintiffs?|pltfs?|defendants?|defts?)\b", " ", t)
    return " ".join(t.replace("_", " ").split()).strip(" -,:;")


def _value(date: str, tag: str, name: str) -> dict[str, Any]:
    return {"date": date, "tag": tag, "source": {"name": name}}


def transcript_note(notes: Any) -> str | None:
    """A transcript-received date written in a Notes field ("Transcript rec'd
    5/2/26"): a date in the same sentence as the word transcript."""
    for clause in re.split(r"[.;\n]", str(notes or "")):
        if not _TRANSCRIPT.search(clause):
            continue
        m = _NOTE_DATE.search(clause)
        iso = dd.to_iso(m.group(0)) if m else None
        if iso:
            return iso
    return None


def _saved(f: dict[str, Any]) -> str | None:
    days = [d for d in (dd.to_iso(f.get(k)) for k in ("created", "modified")) if d]
    return min(days) if days else None


def _entries(
    events: list[dict[str, Any]], rows: list[dict[str, Any]], files: list[dict[str, Any]]
) -> list[tuple[str, str, Any]]:
    """``(kind, the words naming who is deposed, payload)``, the screen first
    (it names deponents best), then the calendar, then transcripts."""
    out: list[tuple[str, str, Any]] = []
    for r in rows:
        if r.get("tab") == dd.DEPOSITIONS:
            off = _OFF_SCREEN.search(str(r.get("description") or ""))
            out.append(("screen", str(r.get("deponent") or r.get("party") or ""), {**r, "date": None} if off else r))
    for e in events:
        subj = " ".join(str(e.get("subject") or "").split())
        day = str(e.get("startTime") or "")[:10]
        skip = _NOT_THE_DEPO.search(subj) or _OFF.search(subj)
        if e.get("isDeleted") or not _DEPO.search(subj) or skip or not dd.to_iso(day):
            continue
        who = _deponent_text(subj) or subj
        out.append(("calendar", who, (day, courtdates.LTB if e.get("ltb") else courtdates.STAFF)))
    for f in files:
        name = str(f.get("name") or "")
        if f.get("deleted") or _EMAIL.match(name) or str(f.get("ext") or "").lower() in (".msg", ".eml"):
            continue
        day = _saved(f)
        if _TRANSCRIPT.search(name) and not _NOT_THE_DEPO.search(name) and day:
            out.append(("file", _deponent_text(name) or name, (day, name)))
    return out


def _new(name: str, role: str) -> dict[str, Any]:
    return {"deponent": name, "role": role, "calendar": [], "screen": [], "file": []}


def _role(text: str, words: dict[str, set[str]]) -> str:
    side = side_of(text, words)
    return _ROLE_OF[side] if side else ROLE_WITNESS


def _homes(entries: list[tuple[str, str, Any]]) -> list[frozenset[str]]:
    """The people the screen and the calendar name: each fullest name (one no
    other name holds all of). A transcript's file name carries words that are
    not a name ("(old)"), so it joins a person and never defines one."""
    named = {frozenset(nw) for k, who, _p in entries if k != "file" and (nw := _name_words(who))}
    return [s for s in named if not any(s < o for o in named)]


def _group(entries: list[tuple[str, str, Any]], words: dict[str, set[str]]) -> list[dict[str, Any]]:
    """One deponent per name; an entry naming only a side joins the one deponent
    of that role, or stands as its own (a transcript alone does not). A name
    that fits more than one deponent ("Dr. Smith" beside Jane and Robert
    Smith) joins neither: it stands as its own row, every date "Not in file"."""
    homes = _homes(entries)
    by_home: dict[frozenset[str], dict[str, Any]] = {}
    unsure: dict[str, dict[str, Any]] = {}
    loose = []
    for kind, who, payload in entries:
        nw = _name_words(who)
        if not nw:
            loose.append((kind, who, payload))
            continue
        fits = [h for h in homes if same_name(nw, h)]
        if not fits:  # a transcript naming no one the screen or calendar names: its own deponent
            homes.append(frozenset(nw))
            fits = homes[-1:]
        if len(fits) != 1:
            name = _clean_name(who)
            unsure.setdefault(name.lower(), {**_new(name, _role(who, words)), "note": AMBIGUOUS})
            continue
        if fits[0] not in by_home:
            by_home[fits[0]] = _new(_clean_name(who), _role(who, words))
        by_home[fits[0]][kind].append(payload)
    people = list(by_home.values()) + list(unsure.values())
    for kind, who, payload in loose:
        role = _role(who, words)
        same = [p for p in people if p["role"] == role and "note" not in p]
        if role == ROLE_WITNESS or (not same and kind == "file"):
            continue
        p = same[0] if len(same) == 1 else None
        if p is None:
            p = _new(_clean_name(who) or role.title(), role)
            people.append(p)
        p[kind].append(payload)
    return people


def _row(p: dict[str, Any], t: str) -> dict[str, Any]:
    row: dict[str, Any] = {"deponent": p["deponent"], "role": p["role"], **{f: dict(NONE) for f in FIELDS}}
    if "note" in p:
        row["note"] = p["note"]
    cal = p["calendar"]
    ahead, past = (sorted(x for x in cal if x[0] >= t), sorted(x for x in cal if x[0] < t))
    if ahead:
        row["date_set"] = _value(ahead[0][0], TAG_CALENDAR, ahead[0][1])
    if past:
        row["date_taken"] = _value(past[-1][0], TAG_CALENDAR, past[-1][1])
    dates = sorted(d for r in p["screen"] if (d := dd.to_iso(r.get("date"))))
    if not row["date_set"]["date"] and any(d >= t for d in dates):
        row["date_set"] = _value(min(d for d in dates if d >= t), TAG_DETAILS, dd.SCREEN)
    if not row["date_taken"]["date"] and any(d < t for d in dates):
        row["date_taken"] = _value(max(d for d in dates if d < t), TAG_DETAILS, dd.SCREEN)
    noted = sorted(d for r in p["screen"] if (d := transcript_note(r.get("notes"))))
    taken = row["date_taken"]["date"]
    # The first transcript saved on or after the Date Taken (an older one is an
    # earlier deposition's); with no Date Taken, the latest one saved.
    saved = sorted(x for x in p["file"] if not taken or x[0] >= taken)
    if noted:
        row["transcript_in"] = _value(noted[-1], TAG_DETAILS, dd.SCREEN)
    elif saved:
        day, name = saved[0] if taken else saved[-1]
        row["transcript_in"] = _value(day, TAG_SAVED, name)
    return row


def depositions(
    m: dict[str, Any],
    events: list[dict[str, Any]] | None,
    details: list[dict[str, Any]] | None,
    files: list[dict[str, Any]],
    today: dt.date,
) -> dict[str, Any]:
    """One matter: ``{calendar_read, details_read, rows: [{deponent, role,
    date_set, date_taken, transcript_in}]}``, plaintiffs, defendants, then
    witnesses, each by name. ``events`` / ``details`` None: that source was not
    read for this matter."""
    people = _group(_entries(events or [], details or [], files), names(m))
    rows = [_row(p, today.isoformat()) for p in people]
    rows.sort(key=lambda r: (_ORDER[r["role"]], r["deponent"].lower()))
    return {"calendar_read": events is not None, "details_read": details is not None, "rows": rows}
