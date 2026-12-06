"""The one re-cut pass inside ``map`` (visit-first form), run at most once per unit. $0.

``compose_visits`` calls ``run`` after every packet is written. The inputs
come from the answers (``medchron/visits/recut`` decides what moves):

* a visit packet whose answer holds a count of entries code does not accept:
  each entry date other than the visit's becomes a move of that visit's
  sections on which code finds the date printed as a heading;
* a writer's ``NOT-THIS-VISIT | MM/DD/YYYY | (FILE: <name>, p. <x>) | ...``
  row in a visit packet's answer;
* a residual window's entry whose date and provider (as the firm's canon
  spells it) are a visit's date and facility, with the pages it cites.

With no input the pass records that it ran and changes nothing. Otherwise
the cut is rebuilt from the unit's files and ``visit_cut``'s recorded page
labels (no request is sent), re-cut, and written again (``visits.json``,
the packets, the set-aside rows of ``pages.jsonl``). A new packet whose text
is byte-for-byte an old packet's keeps that old number, and so its chunk
sha and its map; every other new packet takes a number after the old ones.
The maps of each old number not kept are renamed ``.retired`` with its
chunk text and sha, so ``map`` composes only the changed packets and
``assemble`` never reads a retired answer.

``visit_recut.json`` records the pass (its inputs, what moved, what joined,
the packets kept and retired, and the ``RULES`` it ran under); its presence
is the cap. A record from older rules is not: ``map`` run again (a resume
naming it) redoes the pass under today's rules from the record's own inputs,
never from the answers, because the answers that carried them belong to
packets the first pass retired. The old record is kept as ``PREV``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..medchron.visits import labels as L, layout as LY, record as R, signals as S, words as W
from ..medchron.visits.cut import PartitionError, cut
from ..medchron.visits.packets import RESIDUAL, VISIT, Packet, build
from ..medchron.visits.recut import Moves, recut
from .base import StageRun
from .chunking import sha

RECORD = "visit_recut.json"
PREV = "visit_recut.prev.json"
#: The re-cut's rules. Raised when a change to ``recut`` would move sections
#: differently, so a held unit's pass is redone under the fix (2: a writer's
#: date must be a date some visit of the cut has, 2026-12-06).
RULES = 2


def current(d: Path) -> bool:
    """The cap holds: the pass ran under today's rules, or an older pass moved
    nothing the rules decide (no writer row and no residual entry), so today's
    rules would cut the same."""
    try:
        rec = json.loads((d / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if int(rec.get("rules") or 1) >= RULES:
        return True
    got = rec.get("inputs") if isinstance(rec, dict) else None
    return not (isinstance(got, dict) and (got.get("not_this_visit") or got.get("residual_entries")))


def saved_inputs(d: Path) -> dict[str, Any] | None:
    """The inputs an older pass recorded; its record is moved aside as ``PREV``."""
    p = d / RECORD
    if not p.is_file():
        return None
    try:
        got = json.loads(p.read_text(encoding="utf-8")).get("inputs")
    except ValueError:
        return None
    p.replace(d / PREV)
    return got if isinstance(got, dict) else None


NOT_THIS_VISIT = re.compile(r"(?mi)^\s*[-*]?\s*NOT-THIS-VISIT\s*\|\s*([^|]+?)\s*\|\s*(.*?)\s*(?:\||$)")
CITE = re.compile(r"\(FILE:\s*(?P<name>[^,()]+?)\s*,\s*pp?\.\s*(?P<pages>\d[\d,\s\-–]*)\)")


def pages_of(spec: str) -> list[int]:
    """`3`, `3-5`, `3, 7` as page numbers."""
    out: list[int] = []
    for part in re.split(r"\s*,\s*", spec.strip()):
        a, _, b = part.replace("–", "-").partition("-")
        if a.strip().isdigit():
            lo = int(a)
            hi = int(b) if b.strip().isdigit() else lo
            out += list(range(lo, min(hi, lo + 500) + 1))
    return out


def cites(text: str, names: dict[str, str]) -> list[tuple[str, list[int]]]:
    """(file id, pages) of each FILE cite in `text` whose name is a file of the unit."""
    return [(names[m["name"]], pages_of(m["pages"])) for m in CITE.finditer(text or "") if m["name"] in names]


def _names(rec: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for v in rec.get("visits") or []:
        for row in [*(v.get("kept") or []), *(v.get("aside") or []), *(v.get("addenda") or [])]:
            out.setdefault(str(row["file"]), str(row["file_id"]))
    for row in rec.get("residual") or []:
        out.setdefault(str(row["file"]), str(row["file_id"]))
    return out


def inputs(d: Path, rec: dict[str, Any], rows: list[dict[str, Any]], holds: list[dict[str, Any]]) -> dict[str, Any]:
    """The re-cut's three inputs, read from the answers of this unit's packets."""
    from .compose_visits import entries_of, map_texts

    names = _names(rec)
    visits = R.visits_by_id(rec)
    held = {int(h["i"]) for h in holds}
    ntv: list[dict[str, Any]] = []
    res: list[dict[str, Any]] = []
    for row in rows:
        for txt in map_texts(d, int(row["i"])):
            if row["kind"] == VISIT:
                own = str((visits.get(str(row["vid"])) or {}).get("date") or "")
                ntv += _visit_moves(row, txt, names, own, int(row["i"]) in held, entries_of)
            elif row["kind"] == RESIDUAL:
                res += _residual_entries(row, txt, names, entries_of)
    return {"not_this_visit": ntv, "residual_entries": res, "holds": holds}


def _visit_moves(row: dict[str, Any], txt: str, names: dict[str, str], own: str, held: bool, entries_of: Any) -> list:
    """The moves one visit packet's answer asks for: its NOT-THIS-VISIT rows,
    and when it is held, each entry dated other than the visit."""
    vid = str(row["vid"])
    out = []
    for m in NOT_THIS_VISIT.finditer(txt):
        for date in S.dates_in(m.group(1))[:1]:
            for fid, pages in cites(m.group(2), names) or [("", [])]:
                out += [{"vid": vid, "date": date, "file_id": fid, "page": page} for page in pages or [None]]
    if held:
        dates = [(S.dates_in(e.splitlines()[0]) or [own])[0] for e in entries_of(txt)]
        out += [{"vid": vid, "date": dt, "file_id": "", "page": None} for dt in dates if dt != own]
    return out


def _residual_entries(row: dict[str, Any], txt: str, names: dict[str, str], entries_of: Any) -> list:
    """Each entry of a residual window's answer, with its date, provider and
    the window's pages it cites."""
    allowed = {int(x[1]) for x in row.get("pages") or []}
    out = []
    for e in entries_of(txt):
        lines = e.splitlines()
        date = (S.dates_in(lines[0]) or [""])[0]
        provider = lines[1].split("|", 1)[0].strip() if len(lines) > 1 else ""
        for fid, pages in cites(e, names):
            keep = sorted(set(pages) & allowed)
            if date and provider and keep and fid in (row.get("file_ids") or []):
                out.append({"date": date, "provider": provider, "file_id": fid, "pages": keep})
    return out


def renumber(old: list[dict[str, Any]], d: Path, new: list[Packet]) -> tuple[list[int], list[int]]:
    """Number the new packets: an unchanged text keeps its old number, the rest
    follow the old ones. Returns (kept numbers, retired numbers)."""
    by_sha = {sha(R.packet_text(d, row)): int(row["i"]) for row in old}
    top = max((int(row["i"]) for row in old), default=0)
    taken: set[int] = set()
    for p in new:
        i = by_sha.get(sha(p.text))
        if i is not None and i not in taken:
            p.i = i
        else:
            top += 1
            p.i = top
        taken.add(p.i)
    new.sort(key=lambda p: p.i)
    olds = {int(row["i"]) for row in old}
    return sorted(olds & taken), sorted(olds - taken)


def retire(d: Path, i: int) -> None:
    """Old packet `i`'s answers out of every reader's way, kept beside as ``.retired``."""
    from . import compose as C

    whole, parts = C.outputs_for(d, i)
    for p in [whole, *parts, d / f"chunk-{i:02d}.txt", d / f"chunk-{i:02d}.sha"]:
        if p.is_file():
            p.replace(p.with_name(p.name + ".retired"))
    C.clear_outputs(d, i)
    C.failed_marker(d, i).unlink(missing_ok=True)
    C.clear_unread(d, i)


def redecide(sr: Any, d: Path, c2: Any) -> set[str]:
    """``relation.json`` decided again on the re-cut and written before any
    packet is built: a visit that gained pages, or a visit another joined, is
    judged as it now stands, and each HISTORY visit's short entry and its
    pages line are rebuilt from its re-cut pages. A visit that became
    TREATMENT is sent to the writer. The listed runs and the pages left out
    are kept as ``visit_cut`` wrote them. Returns the HISTORY visits code
    writes (``visit_cut.SHORT_HISTORY``)."""
    from ..medchron.visits import relation as RL
    from .visit_cut import SHORT_HISTORY, claim

    old = LY.relation(d)
    if old is None:
        return set()
    cl = claim(sr)
    rel = RL.decide(c2, cl)
    was = {str(r.get("vid")): r.get("relation") for r in old.get("visits") or []}
    keep = {k: v for k, v in old.items() if k not in ("key", "tables", "switches_on", "counts", "visits")}
    RL.write(d, c2, cl, rel, keep)
    changed = sorted(vid for vid, dec in rel.items() if was.get(vid) != dec.relation)
    if changed and hasattr(sr, "log"):
        sr.log(f"visit re-cut: relation decided again; {len(changed)} visit(s) new or changed: {changed}")
    return RL.history(rel) if SHORT_HISTORY else set()


def run(sr: StageRun, d: Path, rows: list[dict[str, Any]], holds: list[dict[str, Any]]) -> bool:
    """The re-cut, once. True when it changed the packets (``map`` composes the new ones)."""
    from .visit_cut import unit_files

    rec = R.read(d) or {}
    got = saved_inputs(d)
    if got is not None:
        sr.log(f"visit re-cut {sr.unit.unit}: redone under rules {RULES} from the earlier pass's recorded inputs")
    else:
        got = inputs(d, rec, rows, holds)
    out: dict[str, Any] = {"inputs": got, "changed": False, "rules": RULES}
    if not (got["not_this_visit"] or got["residual_entries"] or holds):
        _write(d, out)
        return False
    max_tokens = int(sr.cfg.get("levers", "compose_max_tokens", 128000))
    moves = Moves()
    try:
        c = cut(unit_files(sr), sr.cfg, labels=L.Replay(rec.get("page_labels")))
        c2 = recut(c, got["not_this_visit"], got["residual_entries"], moves)
    except PartitionError as exc:
        sr.log(
            f"visit re-cut {sr.unit.unit}: refused, the re-cut broke the partition invariant ({exc}); the cut stands"
        )
        _write(d, {**out, "refused": str(exc)})
        return False
    gone = LY.left_out_pages(LY.relation(d))
    words = W.ceilings(c2, sr.cfg)
    packets = build(c2, max_tokens, redecide(sr, d, c2), gone, words)
    kept, retired = renumber(rows, d, packets)
    out.update(moves=moves.__dict__, kept=kept, retired=retired, changed=bool(retired) or len(packets) != len(kept))
    if out["changed"]:
        for i in retired:
            retire(d, i)
        R.write(d, c2, packets, int(rec.get("packet_chars") or 0),
                {"page_labels": rec.get("page_labels") or {}, W.KEY: words})  # fmt: skip
    _write(d, out)
    sr.log(
        f"visit re-cut {sr.unit.unit}: {len(moves.moved)} section(s) moved, {len(moves.refused)} move(s) refused "
        f"(no heading date of another visit), {len(moves.joined)} join(s), {len(moves.residual_joined)} residual "
        f"page set(s) joined a visit; {len(kept)} packet(s) kept, {len(retired)} retired, "
        f"{len(packets) - len(kept)} to compose"
    )
    return bool(out["changed"])


def _write(d: Path, obj: dict[str, Any]) -> None:
    (d / RECORD).write_text(json.dumps(obj, indent=1, default=list) + "\n", encoding="utf-8")
