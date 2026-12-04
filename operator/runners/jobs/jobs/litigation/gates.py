"""The mechanical gates: nothing reaches the firm until every rule passes.

Every rule of the hand run's ``qa.py``, plus the ones its failures added:

* settlement scan: an open matter whose read text carries settlement words
  must have every hit resolved by pass 3 (a settlement stated plainly in an
  email was missed once);
* no future dates (only the next court date may be ahead), and every date
  in ``YYYY-MM-DD``;
* every date and every status has a source, and every source is a file on
  that matter;
* the Smokeball SAVE date is not a court date: a value whose date equals its
  source file's saved date, and which its source's text does not carry in any
  common form, is refused (a third of the second read's overturns were this);
* an unreadable or missing file is never absence: each one is named in the
  matter's flags;
* the BUILT workbook carries no internal vocabulary (``leak_scan``).

Each rule returns the items it refuses; ``passed`` is every list empty.
Since 2026-12-03 one value no longer holds the whole list: the run clears each
value a rule would refuse before the gates judge (``notinfile.py``), so it
prints "Not in file", and the rules that name an absence (``ABSENT_RULES``)
are recorded in ``notes``, not ``issues``.
``notes`` (``soft_notes``) are recorded and never held on: papers sent out
for service after the service date is a legitimate re-service. A court-only
list (``discovery=False``) does not judge discovery values it did not read.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Callable

from . import defstatus, identity, vocab

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EM_DASH = "—"
LEAK_PATTERNS = [
    ("hex id", re.compile(r"\b(?=[0-9a-f]{0,31}[a-f])(?=[0-9a-f]{0,31}[0-9])[0-9a-f]{8,32}\b")),
    ("uuid", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    (
        "internal process wording",
        re.compile(
            r"(?i)\b(second read|first read|third read|verifier|double-check|overturn\w*|re-?read|pass [123])\b"
        ),
    ),
    ("storage error", re.compile(r"(?i)nosuchkey")),
    ("internal file name", re.compile(r"(?i)\b[\w-]+\.(json|jsonl|py|sh|yaml)\b|\bread[123]\b|\bupload_manifest\b")),
    ("doc reference", re.compile(r"(?i)\[doc ?\d+\]|\bdoc_ref\b|\bfile_id\b")),
    ("encoding jargon", re.compile(r"(?i)\bcp1252\b")),
    ("status-note jargon", re.compile(r"(?i)normalized status note|source_first_read")),
    ("em dash", re.compile(EM_DASH)),
]
TextOf = Callable[[str, str], "str | None"]
#: 2026-11-02: a defaulted defendant printed "Served, no answer in file" beside
#: its own note "default entered <date>". The run settles this before the gates
#: (``defstatus.reconcile`` in ``run.final``); a list that still carries one is
#: refused, never sent with the contradiction.
NOTE_RULE = "note states a default, dismissal or answer but status says no answer"
#: A status marked derived that its own events do not give. The run sets it from
#: them just before the gates, so this is only a list changed by another hand
#: (a hand finish, a stored report edited): refused, never printed.
DERIVED_RULE = "status does not follow from its events"
NOT_ON_MATTER = "source is not a file on the matter"
SAVE_DATE = "date is the Smokeball save date, not in the document"
#: 2026-12-03, the firm's spec: a value that is not in the file prints "Not in
#: file" and never holds the whole list. These rules name an ABSENCE (nothing to
#: clear): they are recorded in ``notes`` and the list goes out. Every other
#: per-value rule is settled before the gates by ``notinfile.settle`` (the bad
#: value cleared, so it prints "Not in file"); one still standing after that
#: holds, because the list would print it. What holds the whole list is what
#: makes the whole list wrong: a matter not read, a duplicate, internal text, a
#: settlement mention no pass checked.
ABSENT_RULES = ("filed case with no complaint date", "no defendants", "answered but no answer date")
#: The ``notes`` key the absences are recorded under.
PRINTED_NOT_IN_FILE = "printed as Not in file"


def _dated(m: dict[str, Any], discovery: bool = True) -> list[tuple[str, dict[str, Any]]]:
    """Every value on a matter that carries a date, by a readable path.
    ``discovery=False`` (a court-only list, 2026-10-23): the discovery values
    were not read this run and are not on the list, so they are not judged;
    on one real court-only list 37 of the 48 held items were discovery."""
    out = [("complaint_filed", m.get("complaint_filed") or {}), ("next_court_date", m.get("next_court_date") or {})]
    for d in m.get("defendants") or []:
        out += [(f"{d.get('name')}: {f.replace('_', ' ')}", d.get(f) or {}) for f, _k in identity.DATED_FIELDS]
    if not discovery:
        return [(p, v) for p, v in out if isinstance(v, dict)]
    for i, r in enumerate(m.get("discovery_propounded") or []):
        out.append((f"discovery propounded #{i + 1}", r))
    for i, r in enumerate(m.get("discovery_served_on_client") or []):
        out += [(f"discovery served on client #{i + 1}", r), (f"responses #{i + 1}", r.get("responses_served") or {})]
    return [(p, v) for p, v in out if isinstance(v, dict)]


def _status(m: dict[str, Any]) -> str:
    cs = m.get("case_status")
    return str((cs or {}).get("value") or "") if isinstance(cs, dict) else str(cs or "")


def _all_uim(m: dict[str, Any]) -> bool:
    ds = m.get("defendants") or []
    return bool(ds) and all(d.get("status") == vocab.UIM for d in ds)


def date_forms(iso: str) -> list[str]:
    d = dt.date.fromisoformat(iso)
    mon, mo3 = d.strftime("%B"), d.strftime("%b")
    return [
        iso,
        f"{d.month:02d}/{d.day:02d}/{d.year}",
        f"{d.month}/{d.day}/{d.year}",
        f"{d.month:02d}/{d.day:02d}/{d.year % 100:02d}",
        f"{d.month}/{d.day}/{d.year % 100:02d}",
        f"{d.month:02d}-{d.day:02d}-{d.year}",
        f"{mon} {d.day}, {d.year}",
        f"{mo3} {d.day}, {d.year}",
        f"{mo3}. {d.day}, {d.year}",
        f"{d.day} {mon} {d.year}",
        # An email header's day-first abbreviation ("Mon, 12 Jan 2026"), and
        # the dashed form some forms print, 2026-10-24.
        f"{d.day} {mo3} {d.year}",
        f"{d.day:02d} {mo3} {d.year}",
        f"{d.day}-{mo3}-{d.year}",
        f"{d.day:02d}-{mo3}-{d.year}",
    ]


def text_carries(text: str, iso: str) -> bool:
    """The date appears in the text in a written form. Court forms often
    print a filled date as spaced characters ("1 / 2 5 / 2 0 2 7", Yolo's CMC
    notice, 2026-10-06), so the comparison is also made with all whitespace
    removed; every digit must still match.

    No digit may touch either end of a match, in every comparison: without
    that, "1 Jan 2026" is found inside "21 Jan 2026" and "1/2/2026" inside
    "11/2/2026", a different day passing as the cited one (2026-10-24)."""
    forms = [f.lower() for f in date_forms(iso)]

    def found(hay: str, needles: list[str]) -> bool:
        return any(re.search(r"(?<!\d)" + re.escape(n) + r"(?!\d)", hay) for n in needles)

    flat = " ".join(text.split()).lower()
    if found(flat, forms):
        return True
    squeezed = "".join(text.split()).lower()
    if found(squeezed, ["".join(f.split()) for f in forms]):
        return True
    # A blank filled by hand ("January __12__, 2026") or a comma the OCR dropped
    # ("Executed on April 21 2026"), 2026-10-23.
    bare = re.sub(r"[_,]", "", squeezed)
    return found(bare, [re.sub(r"[_,]", "", "".join(f.split())) for f in forms])


def _case_rules(m: dict[str, Any], n: str, out: dict[str, list[Any]]) -> None:
    cs = _status(m)
    if cs not in vocab.CASE_STATUSES:
        out["case status not normalized"].append((n, cs))
    if cs != vocab.UNCLEAR and not (m.get("case_status") or {}).get("source"):
        out["case status without source"].append(n)
    if not str(m.get("responsible") or "").strip():
        out["no responsible person"].append(n)
    # "Unclear" is not a claim the case was filed: it reaches the firm as unclear,
    # with the reader's reason, instead of holding every other matter's list.
    filed = cs not in (vocab.NOT_FILED, vocab.UNCLEAR)
    if filed and not (m.get("complaint_filed") or {}).get("date") and not _all_uim(m):
        out["filed case with no complaint date"].append((n, cs))
    if not m.get("defendants") and cs != vocab.NOT_FILED:
        out["no defendants"].append(n)
    if EM_DASH in json.dumps(m, ensure_ascii=False):
        out["em dash in text"].append(n)


#: How each date rule names its item in ``gates.json`` (the rest: matter, path, date).
_ITEM: dict[str, Callable[[str, str, Any], tuple[Any, ...]]] = {
    "date without source": lambda n, p, d: (n, p),
    "next court date is in the past (active case)": lambda n, p, d: (n, d),
}


def date_problems(path: str, v: dict[str, Any], t: str, cs: str) -> list[str]:
    """The date rules one value breaks (``t`` is today, ISO; ``cs`` the case
    status). One home: the gates judge with it, and ``notinfile`` clears what
    it names before the list is built."""
    d = v.get("date")
    if d is None:
        return []
    if not (isinstance(d, str) and DATE.match(d)):
        return ["date not YYYY-MM-DD"]
    out = [] if v.get("source") else ["date without source"]
    if path == "next_court_date":
        if d < t and cs in (vocab.ACTIVE, vocab.STAYED):
            out.append("next court date is in the past (active case)")
    elif d > t:
        out.append("future date")
    return out


def _date_rules(m: dict[str, Any], n: str, t: str, out: dict[str, list[Any]], discovery: bool = True) -> None:
    cs = _status(m)
    for path, v in _dated(m, discovery):
        for rule in date_problems(path, v, t, cs):
            out[rule].append(_ITEM.get(rule, lambda n, p, d: (n, p, d))(n, path, v.get("date")))


def _defendant_rules(m: dict[str, Any], n: str, out: dict[str, list[Any]], today: dt.date) -> None:
    for d in m.get("defendants") or []:
        st = d.get("status")
        if st not in vocab.DEFENDANT_STATUSES:
            out["defendant status not normalized"].append((n, d.get("name"), st))
        if not defstatus.asserted(d) and st != defstatus.derive(d, today):
            out[DERIVED_RULE].append((n, d.get("name"), st, defstatus.derive(d, today)))
        ans = (d.get("answered") or {}).get("date")
        if st in (vocab.ANSWERED, vocab.ANSWERED_ORIGINAL) and not ans:
            out["answered but no answer date"].append((n, d.get("name")))
        if ans and st in vocab.NO_ANSWER:
            out["answer date but status says no answer"].append((n, d.get("name"), st))
        if (d.get("served") or {}).get("date") and st in (vocab.NOT_SERVED, vocab.OUT_FOR_SERVICE):
            out["served date but status says not served"].append((n, d.get("name")))
        said = defstatus.contradiction(d)
        if said is not None:
            out[NOTE_RULE].append((n, d.get("name"), st, said))


def soft_notes(ms: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """Recorded, never held on. Papers sent out AFTER the service date is a
    legitimate order when a defendant is served again, so it is not a rule."""
    later = []
    for m in ms:
        for d in m.get("defendants") or []:
            sent, served = (d.get("sent_for_service") or {}).get("date"), (d.get("served") or {}).get("date")
            if isinstance(sent, str) and isinstance(served, str) and sent > served:
                later.append((str(m.get("number") or m.get("matter_id")), d.get("name"), sent, served))
    return {"sent out for service after the service date (re-service?)": later} if later else {}


def rule_matters(ms: list[dict[str, Any]], today: dt.date, discovery: bool = True) -> dict[str, list[Any]]:
    """The qa.py rules, matter by matter."""
    t = today.isoformat()
    out: dict[str, list[Any]] = {
        k: []
        for k in (
            "duplicate matter",
            "case status not normalized",
            "no responsible person",
            "filed case with no complaint date",
            "future date",
            "date not YYYY-MM-DD",
            "next court date is in the past (active case)",
            "no defendants",
            "defendant status not normalized",
            "date without source",
            "case status without source",
            "answered but no answer date",
            "answer date but status says no answer",
            "served date but status says not served",
            NOTE_RULE,
            DERIVED_RULE,
            "em dash in text",
        )
    }
    seen: dict[str, int] = {}
    for m in ms:
        n = str(m.get("number") or m.get("matter_id"))
        seen[n] = seen.get(n, 0) + 1
        _case_rules(m, n, out)
        _date_rules(m, n, t, out, discovery)
        _defendant_rules(m, n, out, today)
    out["duplicate matter"] = [n for n, k in seen.items() if k > 1]
    return out


def source_problem(
    mid: str, v: Any, files: dict[str, set[str]], saved: dict[str, dict[str, set[str]]], text_of: TextOf
) -> str | None:
    """The source rule one value breaks, or None: its source is not a file on
    the matter, or its date is that file's Smokeball save date and the file's
    text does not carry it. One home, as ``date_problems``."""
    src = v.get("source") if isinstance(v, dict) else None
    if not src:
        return None
    fid = str(src.get("file_id") or "")
    if fid not in files.get(mid, set()):
        return NOT_ON_MATTER
    d = v.get("date")
    if not (isinstance(d, str) and DATE.match(d)) or d not in saved.get(mid, {}).get(fid, set()):
        return None
    text = text_of(mid, fid)
    return None if text is not None and text_carries(text, d) else SAVE_DATE


def rule_sources(
    ms: list[dict[str, Any]],
    files: dict[str, set[str]],
    saved: dict[str, dict[str, set[str]]],
    text_of: TextOf,
    discovery: bool = True,
) -> dict[str, list[Any]]:
    """Every source is a file on the matter; a save date is not a court date."""
    out: dict[str, list[Any]] = {NOT_ON_MATTER: [], SAVE_DATE: []}
    for m in ms:
        mid, n = str(m.get("matter_id")), str(m.get("number"))
        for path, v in _dated(m, discovery) + [("case_status", m.get("case_status") or {})]:
            rule = source_problem(mid, v, files, saved, text_of)
            if rule is not None:
                out[rule].append((n, path) if rule == NOT_ON_MATTER else (n, path, v.get("date")))
    return out


def rule_integrity(ms: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """Every unreadable or missing file is named in the matter's flags."""
    out = []
    for m in ms:
        flags = " ".join(str(f) for f in m.get("matter_flags") or [])
        for rec in m.get("integrity") or []:
            if str(rec.get("name") or "") not in flags:
                out.append((m.get("number"), rec.get("name"), rec.get("problem")))
    return {"unreadable or missing file not named on the matter": out}


def settlement_hits(texts: dict[str, str], firm: Any) -> list[str]:
    """File ids whose text carries a settlement term."""
    rx = firm.settlement_rx
    return sorted(fid for fid, t in texts.items() if any(p.search(t) for p in rx))


def rule_settlement(ms: list[dict[str, Any]], hits: dict[str, list[str]]) -> dict[str, list[Any]]:
    out = []
    for m in ms:
        if _status(m) not in vocab.OPEN_STATUSES:
            continue
        reviewed = {str(r.get("file_id")) for r in m.get("settlement_reviewed") or []}
        out += [(m.get("number"), fid) for fid in hits.get(str(m.get("matter_id")), []) if fid not in reviewed]
    return {"settlement-scan hit not resolved": out}


def run(
    ms: list[dict[str, Any]],
    *,
    today: dt.date,
    files: dict[str, set[str]],
    saved: dict[str, dict[str, set[str]]],
    text_of: TextOf,
    hits: dict[str, list[str]],
    discovery: bool = True,
) -> dict[str, Any]:
    issues: dict[str, list[Any]] = {}
    issues.update(rule_matters(ms, today, discovery))
    issues.update(rule_sources(ms, files, saved, text_of, discovery))
    issues.update(rule_integrity(ms))
    issues.update(rule_settlement(ms, hits))
    notes: dict[str, Any] = dict(soft_notes(ms))
    absent = {k: issues.pop(k) for k in ABSENT_RULES if issues.get(k)}
    if absent:
        notes[PRINTED_NOT_IN_FILE] = absent
    issues = {k: v for k, v in issues.items() if v}
    return {"passed": not issues, "issues": issues, "notes": notes}


def leak_scan(xlsx: Path) -> list[tuple[str, str, str]]:
    """(sheet!cell, what, the matched text) for every leak in the built file."""
    from openpyxl import load_workbook

    wb = load_workbook(xlsx, read_only=True)
    out = []
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if not isinstance(c.value, str):
                        continue
                    for what, rx in LEAK_PATTERNS:
                        m = rx.search(c.value)
                        if m:
                            out.append((f"{ws.title}!{c.coordinate}", what, m.group(0)))
    finally:
        wb.close()
    return out


def leak_gate(xlsx: Path, record: Path, stats: dict[str, Any]) -> None:
    """Scan one built workbook and record its stats with what was found; a
    leak deletes the file and fails the run (resumable, ``leak_found``). The
    list and its one-sheet-per-case copy both pass through here."""
    from .outcome import LitigationFailed
    from .tools import dump

    leaks = leak_scan(xlsx)
    dump(record, {**stats, "leaks": leaks})
    if leaks:
        xlsx.unlink(missing_ok=True)
        raise LitigationFailed(
            f"leak_found: the built workbook carries internal text in {len(leaks)} cells: "
            + "; ".join(f"{c} {w}" for c, w, _ in leaks)[:300]
        )
