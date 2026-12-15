"""A kept case's document class, in one place whatever made the case: ``miss.json``'s ``kind``.

A failed job's case gets it from ops-case-save ``save ... kind=<class>`` (ops-triage passes the seat's class).
A case laid by hand gets it from ops-case-save ``lay <lane> <case> --class <class>``, and an existing folder is
stamped with ops-case-save ``class <lane> <case> <class>``; both run ``stamp`` here, which refuses a class no
pack kind does. A class reads when the seat job's own table (seat_job.KIND_OF) or the pack's kind folders
(seat_job.PACK_KINDS) name a kind for it, with or without a revision's mark (``<class>.revise`` or
``revise_<class>``): the same rule the scorer replays by (handover_score.kind_of), never a list kept here.

    python -m workrunner_adapters.case_class stamp <case dir> <class>

Prints one line, codes only: ``CLASSED <lane>/<case> <class>``; exit 2 on a class that does not read or a
folder that is not there.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_job import KIND_OF, PACK_KINDS

#: The one file a case's class is kept in (ops-case-save writes it).
MISS = "miss.json"


def named(case: Path) -> str:
    """The class the case names, as kept in its miss.json, or "" when it keeps none."""
    try:
        kind = json.loads((case / MISS).read_text(encoding="utf-8")).get("kind")
    except (OSError, ValueError, AttributeError):
        return ""
    return kind if isinstance(kind, str) else ""


def bare(klass: str) -> str:
    """The seat's document class without a revision's mark."""
    return klass.removesuffix(".revise").removeprefix("revise_")


def is_revision(klass: str) -> bool:
    return klass.endswith(".revise") or klass.startswith("revise_")


def pack_kind(klass: str) -> str:
    """The pack's kind that does ``klass`` (seat_job.KIND_OF, else a kind folder of the same name), or ""."""
    b = bare(klass)
    kind = KIND_OF.get(b, b)
    held = {p.name for p in PACK_KINDS.iterdir() if p.is_dir()} if PACK_KINDS.is_dir() else set()
    return kind if kind in held else ""


def stamp(case: Path, klass: str) -> None:
    """Keep ``klass`` as the case's class in its miss.json, every other key kept. Refuses (ValueError) a class
    no pack kind does and a folder that is not there; nothing is written then."""
    if not pack_kind(klass):
        raise ValueError("not_a_document_class")
    if not case.is_dir() or case.is_symlink():
        raise ValueError("no_case")
    path = case / MISS
    try:
        miss: Any = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        miss = {}
    if not isinstance(miss, dict):
        miss = {}
    if not miss:
        miss = {"lane": case.parent.name, "job": case.name, "event": "hand_laid"}
        miss["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    miss["kind"] = klass
    tmp = case / f".{MISS}"
    tmp.write_text(json.dumps(miss), encoding="utf-8")
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or args[0] != "stamp":
        print("case_class: usage: stamp <case dir> <class>", file=sys.stderr)
        return 2
    case, klass = Path(args[1]), args[2]
    try:
        stamp(case, klass)
    except ValueError as e:
        print(f"case_class: {e}", file=sys.stderr)
        return 2
    print(f"CLASSED {case.parent.name}/{case.name} {klass}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
