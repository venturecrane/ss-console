"""A $0 rehearsal of a response to an OSC (drafting/osc.py) on a recorded case.

A case is what one real job read, saved: his email, the points and values
answers its two reads returned, the court papers' page texts, the caption
fields and the attorney block. Nothing is called: the recorded answers go
through the same code the job runs (``osc_points.prove``, ``osc_values.check``,
``osc.values_of``, ``osc.document_md``, ``osc_points.differences``), and the
result is scored against a key the person who knows the case wrote:

* each court value the key names (``osc_hearing``, ``cmc`` as YYYY-MM-DD,
  ``department``, ``time``) is the one the code kept;
* his points are in the document word for word, in his order;
* the date line is blank, and no attorney marker sits outside a value place;
* the points the reply states a difference for are the key's ``statements``.

    python -m jobs.drafting.osc_rehearse --frame osc.docx --case case.json --key key.json

prints ``{"misses": [...], "statements": [...]}`` and exits 1 on any miss.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from . import osc, osc_points, osc_values, place


def _papers(case: dict[str, Any]) -> list[osc_values.Paper]:
    return [
        osc_values.Paper(str(p["id"]), str(p["name"]), {int(n): str(t) for n, t in p["pages"].items()}, "")
        for p in case["papers"]
    ]


def _kept(checked: dict[str, Any], key: str) -> str | None:
    v = checked.get(key)
    return None if not v else str(v.get("date") or v.get("value"))


def score(frame: bytes, case: dict[str, Any], key: dict[str, Any]) -> dict[str, Any]:
    of = osc.read_frame(frame)
    if of is None:
        return {"misses": ["the frame file carries no Response to OSC frame"], "statements": []}
    pts = osc_points.prove(case["request"], list(case["points"]))
    checked = osc_values.check(case["values"], _papers(case))
    values = osc.values_of(checked, case.get("fields") or {}, list(case.get("block") or []))
    md = osc.document_md(of, case.get("fields") or {}, list(case.get("block") or []), values, pts.points)
    said = osc_points.differences(pts.points, checked, str(case.get("case_number") or ""))
    misses = [
        f"{name}: kept {_kept(checked, name)!r}, the key says {want!r}"
        for name, want in key.items()
        if name in (osc_values.HEARING, osc_values.CMC, "department", "time") and _kept(checked, name) != want
    ]
    misses += [f"point not word for word: {p}" for p in place.missing([p.text for p in pts.points], md)]
    misses += [f"marker outside a value place: {m}" for m in osc.unplaced_markers(md)]
    if any(re.match(r"^Dated:", ln.strip()) and re.search(r"\d{1,2},", ln) for ln in md.splitlines()):
        misses.append("the Dated line's day is not blank")
    stated = sorted({int(s["point"]) for s in said})
    if "statements" in key and stated != sorted(key["statements"]):
        misses.append(f"statements for points {stated}, the key says {sorted(key['statements'])}")
    return {"misses": misses, "statements": [osc.statement(s) for s in said]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="A $0 rehearsal of a response to an OSC on a recorded case.")
    ap.add_argument("--frame", required=True, type=Path)
    ap.add_argument("--case", required=True, type=Path)
    ap.add_argument("--key", required=True, type=Path)
    a = ap.parse_args(argv)
    got = score(
        a.frame.read_bytes(),
        json.loads(a.case.read_text(encoding="utf-8")),
        json.loads(a.key.read_text(encoding="utf-8")),
    )
    print(json.dumps(got, indent=1))
    return 1 if got["misses"] else 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["main", "score"]
