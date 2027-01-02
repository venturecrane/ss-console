"""The structure check (result_structure.py) replayed at $0 over delivered rows, and its list for the hourly triage.

    python -m document_deliverables.support.result_structure replay <workrunner dir> [--row ID]
    python -m document_deliverables.support.result_structure held <workrunner dir>

``replay`` runs ``result_structure.findings`` on each delivered row's filed Word files (the bytes its check passed,
``checked/<sha256>/<name>``) against the library laid out in the row's home, all of a row's files at once as the check
before filing runs them, and prints one line per Word file: ``ROW <row id> <slot> refs=<n> soft=<0|1>
share=<0.00> <code>=<n>...`` (``slot`` the library folder compared, a kind word; ``none`` when none was), then
``TOTAL <code>=<n>``. ``held`` prints ``STRUCTURE <row id> <code>`` for each open row (neither delivered nor closed) its last check refused by a
structure code, ``STRUCTURE <row id> passed_over`` for each row delivered in the last :data:`PASSED_DAYS` days whose
check before filing passed a structure refusal over (``structure_passed_over``), ``STOCKGAP <row id> <slot>`` for each
open or lately delivered row whose last check found a paper's own slot empty, then ``STRUCTURELISTED``. Ids, kind words, codes and counts only: never a file name or a word of a
document.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.support import result_format, result_structure as rs


def delivered(home: Path) -> tuple[dict[str, Any], list[rs.Made]]:
    """A delivered row's record (its id, matter and library kind) and each file it filed, from the bytes its check
    passed, a new version with its live file as ``row_tools fetch`` laid it out."""
    staged = json.loads((home / "staged" / "staged.json").read_text(encoding="utf-8"))
    kinds = [str(e.get("kind") or "") for e in staged.get("library") or [] if isinstance(e, dict)]
    row = {"id": home.name, "matter_id": staged.get("matter_id"), "document_class": next(iter(kinds), "")}
    made: list[rs.Made] = []
    for f in staged.get("files") or []:
        path = home / "checked" / str(f.get("sha256") or "") / str(f.get("name") or "")
        if not path.is_file():
            continue
        live = next(iter(sorted((home / "case-files" / "files").glob(f"{f.get('target')} *"))), None)
        base = live.read_bytes() if f.get("kind") == "version" and live is not None and live.is_file() else None
        made.append((path.name, path.read_bytes(), base))
    return row, made


#: A row closed another way than by delivery (hand_closed.py, recipe_state.settled).
CLOSED = "closed.json"
#: How long after delivery a row filed past a structure refusal stays on the hourly triage's list.
PASSED_DAYS = 2
#: The word the triage reads for such a row, in the ``STRUCTURE <row> <code>`` shape.
PASSED_WORD = "passed_over"

Line = tuple[str, str, int, bool, float, dict[str, int]]


def _lines(home: Path, row: dict[str, Any], made: list[rs.Made]) -> list[Line]:
    """One line for each Word file: its own answer, or for a file not compared (a note, an exhibit copy, a row with no
    library) the slot ``none`` and the row's own notes."""
    got = rs.findings(home, row, made, {})
    each = {c.name: c for c in got.each}
    out: list[Line] = []
    for name, _data, _live in (m for m in made if m[0].lower().endswith(".docx")):
        c = each.get(name)
        if c is None:
            counted = Counter(str(n["code"]) for n in got.notes if not n.get("file"))
            out.append((home.name, "none", 0, False, 0.0, dict(counted)))
            continue
        counted = Counter(str(f["code"]) for f in [*c.findings, *c.notes])
        slot = c.slot if c.slot and not any(n["code"] == rs.NOT_KIND for n in c.notes) else "none"
        out.append((home.name, slot, c.references, c.soft, c.share, dict(counted)))
    return out


def replay(root: Path, row_id: str = "") -> dict[str, Any]:
    """``{"rows": [(row id, slot, refs, soft, share, {code: n})], "codes": {code: n}}``, one entry per Word file of
    each delivered row under ``root`` (the workspace's workrunner/). A finding's code and a note's are both counted."""
    rows: list[Line] = []
    total: Counter[str] = Counter()
    for done in sorted(root.glob("*/.DELIVERED")):
        home = done.parent
        if row_id and home.name != row_id:
            continue
        try:
            row, made = delivered(home)
        except (OSError, ValueError, AttributeError):
            continue
        for line in _lines(home, row, made):
            total += Counter(line[5])
            rows.append(line)
    return {"rows": rows, "codes": dict(sorted(total.items()))}


def _lately(check: Path, now: float) -> bool:
    try:
        return now - (check.parent / ".DELIVERED").stat().st_mtime < PASSED_DAYS * 86400
    except OSError:
        return False


_SLOT = re.compile(r"^[0-9A-Za-z_.-]{1,80}$")


def _gaps(doc: Any) -> list[str]:
    """The slots a check compared a drafted paper with nothing for, its own holding no paper (paper_slot ``EMPTY``)."""
    from document_deliverables.library.by_hand import paper_slot

    notes = doc.get("notes") or [] if isinstance(doc, dict) else []
    slots = {str(n.get("slot") or "") for n in notes if isinstance(n, dict) and n.get("code") == paper_slot.EMPTY}
    return sorted(s for s in slots if _SLOT.match(s))


def _filed_over(check: Path, doc: Any, now: float) -> bool:
    """A row delivered lately whose check before filing passed a structure refusal over."""
    lately = _lately(check, now)
    notes = doc.get("notes") or [] if isinstance(doc, dict) else []
    return lately and any(isinstance(n, dict) and n.get("code") == rs.PASSED for n in notes)


def held(root: Path, now: float | None = None) -> list[str]:
    """``STRUCTURE <row> <code>`` for each open row under ``root`` whose last check refused it by a structure code,
    ``STRUCTURE <row> passed_over`` for each row lately filed past one, then ``STRUCTURELISTED``: what the hourly
    triage lists. Ids and codes only."""
    mine, out, at = rs.codes() | {result_format.FORMAT_DIFFERS}, [], time.time() if now is None else now
    for check in sorted(root.glob("*/check.json")):
        try:
            doc = json.loads(check.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        delivered = (check.parent / ".DELIVERED").exists()
        if not (check.parent / CLOSED).exists() and (not delivered or _lately(check, at)):
            out += [f"STOCKGAP {check.parent.name} {slot}" for slot in _gaps(doc)]
        if delivered:
            out += [f"STRUCTURE {check.parent.name} {PASSED_WORD}"] if _filed_over(check, doc, at) else []
            continue
        if (check.parent / CLOSED).exists():  # closed another way (hand_closed): nothing of it is waiting
            continue
        found = doc.get("findings") or [] if isinstance(doc, dict) and doc.get("ok") is False else []
        hits = {str(f.get("code")) for f in found if isinstance(f, dict) and f.get("code") in mine
                and (f.get("code") != result_format.FORMAT_DIFFERS or f.get("part") == "structure")}  # fmt: skip
        out += [f"STRUCTURE {check.parent.name} {c}" for c in sorted(hits)]
    return [*out, "STRUCTURELISTED"]


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.result_structure")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("dir")
    r.add_argument("--row", default="")
    sub.add_parser("held").add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "held":
        print("\n".join(held(Path(a.dir))))
        return 0
    got = replay(Path(a.dir), a.row)
    for rid, slot, refs, soft, part, count in got["rows"]:
        said = "".join(f" {c}={n}" for c, n in sorted(count.items()))
        print(f"ROW {rid} {slot} refs={refs} soft={int(soft)} share={part:.2f}{said}")
    for code, n in got["codes"].items():
        print(f"TOTAL {code}={n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["PASSED_DAYS", "PASSED_WORD", "delivered", "held", "main", "replay"]
