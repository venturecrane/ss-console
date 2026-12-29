"""`notinfile`: a value the gates would refuse prints "Not in file"; it never
holds the whole list.

WHY (the firm's spec, 2026-12-03). The gates held the whole list on one item:
a date with no source, a date that was only the file's Smokeball save date, a
date in the future, a source no longer on the matter, a case status with no
source. The firm wants every other case's dates in front of it, and that one
value shown as "Not in file". So before the gates judge, each refused value is
CLEARED here (its date and source set to None, a case status set to "Unclear"),
and the list prints "Not in file" where it stood. Nothing is invented: a
cleared value says only that the file does not support one.

The rules are the gates' own (``gates.date_problems``, ``gates.source_problem``),
so what is cleared is exactly what the gates would have refused. A defendant's
STATED status its own papers contradict is not cleared: that is a conflict, not
an absence, and it still holds. The gates still run afterwards: one of these
rules still standing holds, because the list would print it. A value the last list carried that is
still supported comes back through ``carry`` (``run.final`` settles before it
carries), so "Not in file" prints only where no supported value exists.

``settle`` returns one record per cleared value (matter, path, rule, the value
it had); ``run._gates`` writes them to ``gates.json`` under ``not_in_file``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from . import defstatus, gates, vocab

#: The responsible column's value when the matter names no responsible person.
NOT_IN_FILE = "Not in file"


def _clear(v: dict[str, Any]) -> None:
    v["date"], v["source"] = None, None
    v.pop("event", None)


def _dates(
    m: dict[str, Any], t: str, files: Any, saved: Any, text_of: gates.TextOf, discovery: bool
) -> list[dict[str, Any]]:
    mid, cs, out = str(m.get("matter_id")), gates._status(m), []
    for path, v in gates._dated(m, discovery):
        rules = gates.date_problems(path, v, t, cs)
        src = gates.source_problem(mid, v, files, saved, text_of)
        rules += [src] if src else []
        if rules:
            out.append({"path": path, "rules": rules, "was": v.get("date")})
            _clear(v)
    return out


def _case(m: dict[str, Any], files: Any, saved: Any, text_of: gates.TextOf) -> list[dict[str, Any]]:
    cs, v = gates._status(m), m.get("case_status")
    rules = [] if cs in vocab.CASE_STATUSES else ["case status not normalized"]
    if cs != vocab.UNCLEAR and not (v or {}).get("source"):
        rules.append("case status without source")
    src = gates.source_problem(str(m.get("matter_id")), v or {}, files, saved, text_of)
    rules += [src] if src else []
    if not rules:
        return []
    m["case_status"] = {"value": vocab.UNCLEAR, "source": None}
    return [{"path": "case_status", "rules": rules, "was": cs}]


def _defendants(m: dict[str, Any], today: dt.date) -> None:
    """A derived status follows its events as they now stand (a date cleared
    above may change it). A STATED status is left as it is: one its own papers
    contradict ("served date but status says not served") still holds the list,
    since printing either would be a guess, and that is not an absence."""
    for d in m.get("defendants") or []:
        if not defstatus.asserted(d):
            d["status"] = defstatus.derive(d, today)


def settle_one(
    m: dict[str, Any],
    *,
    today: dt.date,
    files: dict[str, set[str]],
    saved: dict[str, dict[str, set[str]]],
    text_of: gates.TextOf,
    discovery: bool = True,
    statuses: bool = True,
) -> list[dict[str, Any]]:
    """One matter, in place: every value a gate would refuse cleared. Returns
    what was cleared, each record ``{path, rules, was}``. ``statuses=False``
    leaves the derived statuses to the run's own settling (``run.final`` calls
    ``defstatus.settle`` after the carry)."""
    out = _dates(m, today.isoformat(), files, saved, text_of, discovery)
    out += _case(m, files, saved, text_of)
    if "responsible" in m and not str(m.get("responsible") or "").strip():  # a read result has no such key
        m["responsible"] = NOT_IN_FILE
        out.append({"path": "responsible", "rules": ["no responsible person"], "was": ""})
    if statuses:
        _defendants(m, today)
    return out


def settle(ms: list[dict[str, Any]], **kw: Any) -> list[dict[str, Any]]:
    """Every matter (``settle_one``); each record names its matter."""
    out = []
    for m in ms:
        out += [{"number": str(m.get("number") or m.get("matter_id")), **r} for r in settle_one(m, **kw)]
    return out
