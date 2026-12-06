"""An exhibit set rebuilt from the original records over an earlier build
(split from exhibits.py): what goes, what is carried by file, what refuses.

A rebuild starts the numbering over, so everything on the earlier numbers
either goes (``reset_after``), is carried onto the new numbers by the file it
names (``carry``: SMD's page drops), is dropped where its exhibit changed
(``carry``: the audit's verdicts), or refuses the stage (``edits_refusal``:
SMD's hand-written citation edits, which cannot be carried by file).

The earlier map is read from ``page_map.prev.json``, saved once before the
rebuild overwrites ``page_map.json`` and removed only after the carry
succeeded (``prev_map``): a kill between the new map and the carry would
otherwise leave the new map as the "earlier" one on resume, and the earlier
drops would be read as already on the new numbers.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from ..medchron.audit import claims as CL, retired as RT
from . import exhibit_merge_io as IO
from .base import StageRun, read_json
from .limitations_rules import MERGES_FILE

PREV = "page_map.prev.json"

#: Files a later stage wrote on THIS build's numbering that a rebuild makes
#: stale (``reset_after``): the body summarize wrote and the audit and review
#: edited (condense reads it ahead of ``entries_final.md``), condense's short
#: forms, and an unfinished strip's pre-strip chronology.
STALE_AFTER = ("entries_scoped_final.md", "entries_condensed.md", "final-chronology.md.prestrip")


def _sfx(sr: StageRun) -> str:
    return f"-{sr.unit.unit}" if sr.job.joint else ""


def prev_map(out: Path) -> Any:
    """The earlier build's page map: ``page_map.json`` copied to ``PREV`` the
    first time (never over an existing copy, which is the map before an
    interrupted rebuild), and read from that copy. None on a first build."""
    prev, cur = out / PREV, out / "page_map.json"
    if not prev.is_file() and cur.is_file():
        tmp = prev.with_name(PREV + ".tmp")
        shutil.copyfile(cur, tmp)
        tmp.replace(prev)
    return read_json(prev, None) if prev.is_file() else None


def reset_after(sr: StageRun, rd: Path, out: Path) -> None:
    """A rebuild starts the numbering over from the original records, so every
    later artefact that carries the earlier build's numbers goes with it.

    WHY (2026-12-06, a held chronology resumed from map down). The changed
    visits legitimately regrouped one provider's files, and every later
    exhibit moved up by two. ``condense`` reads ``entries_scoped_final.md``
    before ``entries_final.md``; on a first run that file does not exist yet,
    but on the resume it was the earlier run's body on the earlier (merged,
    stripped) numbers, so the document was built from it against the new
    exhibits: "Exhibit 24, p. 2" on a one-page exhibit, three files left
    uncited, and the coverage gate held. The earlier merge record stayed on
    disk and was disclosed though no merge happened. Removing these makes the
    rebuild read exactly what a first run reads."""
    for name in STALE_AFTER:
        p = rd / name
        if p.is_file():
            p.unlink()
            sr.log(f"rebuild: removed {name}, written on the earlier exhibits' numbers")
    (sr.slug_dir / f"strip_result{_sfx(sr)}.json").unlink(missing_ok=True)
    for name in IO.RETIRED_ON_REBUILD:
        if (out / name).is_file():
            (out / name).unlink()
            sr.log(f"rebuild: retired {name}, the earlier document's ledger; the audit and review write it again")
    cache = out / "auditpages"
    if cache.is_dir():
        for f in cache.iterdir():
            if f.is_file():
                f.unlink()
    IO.retire_merge(sr, sr.log)


def changed(old_pm: Any, new_pm: list[dict[str, Any]]) -> set[int]:
    """Exhibit numbers whose files (in order) differ between the two maps,
    including a number only one of them has."""
    if not isinstance(old_pm, list):
        return set()

    def files(pm: list[dict[str, Any]]) -> dict[int, tuple[str, ...]]:
        return {int(e["exhibit"]): tuple(str(f.get("id")) for f in e.get("files") or []) for e in pm}

    a, b = files(old_pm), files(new_pm)
    return {n for n in a.keys() | b.keys() if a.get(n) != b.get(n)}


def _drops(sr: StageRun) -> tuple[Path, Any]:
    p = sr.slug_dir / f"drops{_sfx(sr)}.json"
    return p, (read_json(p, None) if p.is_file() else None)


def edits_refusal(sr: StageRun, old_pm: Any, new_pm: list[dict[str, Any]]) -> str | None:
    """SMD's hand-written citation edits (``drops.json`` ``citation_edits``)
    name exhibits by the earlier numbers inside free text, and cannot be
    carried by file: after a renumbering an edit would land on whatever
    exhibit now has its number, and ``audit/authored`` would attest it
    SUPPORTED unread. So a rebuild that renumbers refuses while any is on
    file, as ``redo_seed.present`` refuses a redo holding a decision."""
    p, body = _drops(sr)
    if not isinstance(body, dict) or not body.get("citation_edits"):
        return None
    moved = changed(old_pm, new_pm)
    if not moved:
        return None
    return (
        f"exhibits_refused:citation_edits_renumbered:{p.name}: SMD's citation edits were written on the earlier "
        f"exhibit numbers and the rebuilt set changes exhibit(s) {sorted(moved)}; an edit cannot be carried by "
        "file, so nothing was renumbered. Rewrite or remove the edits, then resume."
    )


def _retire_verdicts(sr: StageRun, out: Path, moved: set[int]) -> None:
    """Audit rows (keyed by exhibit, page and claim text, ``claims.claim_key``)
    on an exhibit whose files changed: kept, a claim with the same text on the
    renumbered exhibit would reuse a verdict read from a different exhibit.
    A control row also goes when its control exhibit (``-ctl<n>``) changed;
    the retired-controls ledger drops the same keys."""
    if not moved:
        return
    results = out / "audit-results.jsonl"
    rows = CL.read_rows(results)
    gone: set[str] = set()
    kept = []
    for r in rows:
        key = str(r.get("key") or "")
        used = key.rpartition("-ctl")[2] if "-ctl" in key else ""
        ex = r.get("exhibit")
        if (str(ex).isdigit() and int(ex) in moved) or (used.isdigit() and int(used) in moved):
            gone.add(key)
        else:
            kept.append(r)
    if gone:
        IO.write_text(results, "".join(json.dumps(r) + "\n" for r in kept))
        sr.log(f"rebuild: retired {len(gone)} audit verdict(s) on exhibit(s) {sorted(moved)}, whose files changed")
    rp = RT.path(out)
    body = read_json(rp, None) if rp.is_file() else None
    if isinstance(body, dict) and body.get("retired"):
        left = [r for r in body["retired"] if str(r.get("key") or "") not in gone]
        if len(left) != len(body["retired"]):
            IO.write_json(rp, {**body, "retired": left})


def carry(sr: StageRun, out: Path, old_pm: Any, new_pm: list[dict[str, Any]]) -> None:
    """Carry the earlier build's decisions onto the rebuilt numbers, then
    retire the saved earlier map. Skipped (the saved map kept) while an
    interrupted merge's part marker is on file: the earlier map and the drops
    may then be on different numbers, and ``exhibit_merge`` refuses the job."""
    if (sr.slug_dir / "runs" / sr.unit.unit / (MERGES_FILE + ".part")).exists():
        sr.log(f"rebuild: an interrupted merge ({MERGES_FILE}.part) is on file; authored drops not carried")
        return
    if isinstance(old_pm, list):
        p, body = _drops(sr)
        if isinstance(body, dict) and body.get("manual_drops"):
            body["manual_drops"], lost = IO.drops_by_file(old_pm, new_pm, body["manual_drops"])
            IO.write_json(p, body)
            sr.log("rebuild: authored page drops carried to the rebuilt exhibits by file")
            if lost:
                sr.log(f"  !! authored drop(s) no rebuilt exhibit holds, so the page stays: {', '.join(lost)}")
        _retire_verdicts(sr, out, changed(old_pm, new_pm))
    (out / PREV).unlink(missing_ok=True)
