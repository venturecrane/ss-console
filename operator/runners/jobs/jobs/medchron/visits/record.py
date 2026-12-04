"""The cut as written to the run directory, and the form that turns it on. $0.

``runs/<unit>/visits.json``: every visit (date, facility, its kept sections
and its set-aside sections, each with the section that covers it), every
packet of the writer in request order (``packets``), the residual pages and
the counts ``measure`` prints. Packet texts are ``runs/<unit>/visit-packets/
NNN.txt``. A page every line of which was set aside as a repeat print gets a
row in ``pages.jsonl`` (``medchron/pages_record``) naming its cover.

The form: ``runs/<unit>/form.json`` ``visits: visit_first`` (``medchron/form``);
any other value, or none, keeps the per-window writer.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ...filing import full_name
from .. import form as FORM, pages_record as PR
from .cut import Cut
from .packets import RESIDUAL, VISIT, Packet

VISIT_FIRST = "visit_first"
NAME = "visits.json"
PACKET_DIR = "visit-packets"
BY = "visit_cut"


def is_visit_first(slug_dir: Path, unit: str) -> bool:
    """The unit's recorded visits form is `visit_first` (``form.json``)."""
    return FORM._record(Path(slug_dir), unit).get("visits") == VISIT_FIRST


def read(run_dir: Path) -> dict[str, Any] | None:
    p = Path(run_dir) / NAME
    try:
        rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("packets"), list) else None


def packet_text(run_dir: Path, row: dict[str, Any]) -> str:
    return (Path(run_dir) / str(row["file"])).read_text(encoding="utf-8")


def _where(s: Any, lines: list[tuple[int, int, str]] | None = None) -> dict[str, Any]:
    ls = s.lines if lines is None else lines
    return {"sid": s.sid, "file": s.name, "file_id": str(s.file["id"]), "pages": sorted({p for p, _, _ in ls}),
            "lines": len(ls)}  # fmt: skip


def counts(c: Cut, packets: list[Packet]) -> dict[str, Any]:
    vp = [p for p in packets if p.kind == VISIT]
    parts = Counter(p.vid for p in vp)
    pages_per_visit = [len({(s.file_index, p) for s in v.prints.kept for p in s.pages}) for v in c.visits.values()]
    return {
        "visits": len(c.visits),
        "pages_per_visit_max": max(pages_per_visit, default=0),
        "pages_per_visit_median": sorted(pages_per_visit)[len(pages_per_visit) // 2] if pages_per_visit else 0,
        "set_aside_pages": len(set_aside_pages(c)),
        "residual_pages": sum(len({p for p, _, _ in fc.residual}) for fc in c.files),
        "undated_runs": c.undated_sections(),
        "packets": len(vp),
        "residual_windows": len(packets) - len(vp),
        "multi_packet_visits": {vid: n for vid, n in sorted(parts.items()) if n > 1},
    }


def set_aside_pages(c: Cut) -> dict[tuple[str, int], dict[str, Any]]:
    """(file id, page) -> cover, for each page every line of which was set aside."""
    kept: set[tuple[str, int]] = set()
    for fc in c.files:
        kept |= {(str(fc.file["id"]), p) for p, _, _ in fc.residual}
    for v in c.visits.values():
        for s in v.prints.kept:
            kept |= {(str(s.file["id"]), p) for p in s.pages}
        for ad in v.prints.addenda:
            kept |= {(ad.section.file_id, p) for p in ad.section.pages}
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for v in c.visits.values():
        for a in v.prints.set_aside:
            for p in sorted({p for p, _, _ in a.lines}):
                key = (str(a.section.file["id"]), p)
                if key not in kept:
                    out[key] = {"doc": str(a.cover.file["id"]), "file": a.cover.name, "page": a.cover.pages[0],
                                "last": a.cover.pages[-1], "exact": False}  # fmt: skip
    for fc in c.files:
        for ra in fc.aside:
            for p in ra.section.pages:
                key = (str(fc.file["id"]), p)
                if key not in kept:
                    out[key] = {"doc": ra.cover_file_id, "file": ra.cover_file, "page": ra.cover_page,
                                "last": ra.cover_page, "exact": False}  # fmt: skip
    return out


def write(
    run_dir: Path, c: Cut, packets: list[Packet], packet_chars: int, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """visits.json, the packet texts and the set-aside rows of pages.jsonl."""
    run_dir = Path(run_dir)
    pdir = run_dir / PACKET_DIR
    pdir.mkdir(parents=True, exist_ok=True)
    for old in pdir.glob("*.txt"):
        old.unlink()
    rows = []
    for p in packets:
        name = f"{PACKET_DIR}/{p.i:03d}.txt"
        (run_dir / name).write_text(p.text, encoding="utf-8")
        rows.append({"i": p.i, "kind": p.kind, "vid": p.vid, "part": p.part, "parts": p.parts,
                     "sids": p.sids, "file_ids": p.file_ids, "pages": sorted([f, n] for f, n in p.pages), "chars": len(p.text), "file": name})  # fmt: skip
    visits = [
        {
            "vid": v.vid,
            "date": v.date,
            "facility": v.facility,
            "kept": [_where(s) for s in v.prints.kept],
            "aside": [{**_where(a.section, a.lines), "cover": _where(a.cover)} for a in v.prints.set_aside],
            "addenda": [{**_where(ad.section), "amends": list(ad.amends)} for ad in v.prints.addenda],
        }
        for v in c.visits.values()
    ]
    residual = [
        {"file": full_name(fc.file), "file_id": str(fc.file["id"]),
         "pages": sorted({p for p, _, _ in fc.residual}), "whole_pages": {str(k): w for k, w in fc.residual_pages.items()}}
        for fc in c.files if fc.residual
    ]  # fmt: skip
    residual_aside = [
        {**_where(ra.section), "cover": {"file": ra.cover_file, "file_id": ra.cover_file_id, "page": ra.cover_page}}
        for fc in c.files for ra in fc.aside
    ]  # fmt: skip
    rec = {"form": VISIT_FIRST, "packet_chars": packet_chars, "counts": counts(c, packets), "visits": visits,
           "packets": rows, "residual": residual, "residual_aside": residual_aside, **(extra or {})}  # fmt: skip
    tmp = run_dir / (NAME + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    tmp.replace(run_dir / NAME)
    shas = {str(fc.file["id"]): str(fc.file.get("sha256") or "") for fc in c.files}
    keep = [r for r in PR.read(run_dir) if r.get("by") != BY]
    new = [
        PR.row(doc, shas.get(doc, ""), page, PR.EXCLUDED, "repeat_print", PR.CONTAINED, BY, cover=cover)
        for (doc, page), cover in sorted(set_aside_pages(c).items())
    ]
    if new or keep:
        PR.write(run_dir, keep + new)
    return rec


def packet_of(rec: dict[str, Any], i: int) -> dict[str, Any] | None:
    for row in rec.get("packets") or []:
        if int(row.get("i") or 0) == i:
            return row
    return None


def visits_by_id(rec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(v["vid"]): v for v in rec.get("visits") or []}


__all__ = ["VISIT_FIRST", "VISIT", "RESIDUAL", "is_visit_first", "read", "write", "packet_of", "visits_by_id"]
