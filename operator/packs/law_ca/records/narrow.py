"""The pages of one combined file that a request asks for by its date of service, provider or visit.

The select agent marks such an item ``narrow`` and names the one file; it does not guess pages from a
name. Code then reads the file's pages through the Doorway's ``page_text`` read (the seat pulls that one
file): a page with a text layer as its text, a page without one (the common case: large image-only sets,
ADR 0102 amendment 2) as its rendered picture. The pages go to further runs, ``select:pages:<file>:<k>``,
cut like the chronology's read batches (plan.py's units: about 150 text pages or 40 picture pages a run),
each under its own small ceiling. Each run returns, for each narrow item of that file, the ranges of the
pages it was shown that hold the record. Code checks every range lies inside the pages the run was shown
and joins what all runs found: the item becomes ``found`` with a cut per range, or ``not_found`` when no
run found its pages. A file the seat cannot pull, open or render is never sent whole: it is named as
unable to cut (``cannot_cut``). A run whose answer code cannot hold is asked once more, then the job holds.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from packs.law_ca.chronology.plan import BATCH_UNITS, IMAGE_UNITS, TEXT_UNITS
from workrunner.api import Ctx

PAGES_CEILING_MICROS = 3_000_000
RUN_TIMEOUT_S = 1800
#: A page as the seat lays it out: its text, or its picture (the chronology's rendering: gray JPEG).
_PAGE = re.compile(r"^page-(\d+)\.(txt|jpg|jpeg|png)$")
_RANGE = re.compile(r"^\s*(\d+)\s*(?:-|–|to|through)\s*(\d+)\s*$|^\s*(\d+)\s*$")


class Unusable(ValueError):
    """A pages run's answer code cannot hold to the pages it was shown."""


def pages_of(folder: Path) -> list[tuple[int, str, Path]]:
    """The file's pages in order: (page, "text" or "image", the page's file)."""
    out = []
    for p in folder.iterdir():
        m = _PAGE.match(p.name)
        if m:
            out.append((int(m.group(1)), "text" if m.group(2) == "txt" else "image", p))
    return sorted(out)


def batches(pages: list[tuple[int, str, Path]]) -> list[list[tuple[int, str, Path]]]:
    """Pages in runs of at most the chronology's batch units, in page order."""
    out: list[list[tuple[int, str, Path]]] = []
    used = 0
    for page in pages:
        cost = TEXT_UNITS if page[1] == "text" else IMAGE_UNITS
        if not out or used + cost > BATCH_UNITS:
            out.append([])
            used = 0
        out[-1].append(page)
        used += cost
    return out


def _keep_run(ctx: Ctx, items: list[dict[str, Any]], batch: list[tuple[int, str, Path]]) -> list[dict[str, Any]]:
    shown, images = [], []
    for n, kind, path in batch:
        if kind == "text":
            shown.append({"page": n, "text": path.read_text(encoding="utf-8", errors="replace")})
            continue
        name = f"images/page-{n:05d}{path.suffix}"
        kept = dict(ctx.keep(name, path.read_bytes()))
        images.append({"name": name, "sha256": kept["sha256"], "size": kept["size"]})
        shown.append({"page": n, "image": name})
    asked = [{"n": i["n"], "asked": i["asked"]} for i in items]
    data = json.dumps({"items": asked, "pages": shown}, sort_keys=True).encode("utf-8")
    kept = dict(ctx.keep("pages.json", data))
    return [{"name": "pages.json", "sha256": kept["sha256"], "size": kept["size"]}, *images]


def ranges_of(answer: Any, items: list[dict[str, Any]], shown: set[int]) -> dict[int, list[str]]:
    """Each narrow item's ranges in one run's answer, every page inside the pages the run was shown."""
    rows = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise Unusable("the answer carried no items")
    wanted = {i["n"] for i in items}
    out: dict[int, list[str]] = {n: [] for n in wanted}
    for row in rows:
        if not isinstance(row, dict) or row.get("n") not in wanted or not isinstance(row.get("ranges"), list):
            raise Unusable("an item of the answer is not one of the items asked about")
        for raw in row["ranges"]:
            m = _RANGE.match(str(raw))
            if m is None:
                raise Unusable(f"{raw!r} is not a page range")
            first, last = int(m.group(1) or m.group(3)), int(m.group(2) or m.group(3))
            if first > last or not set(range(first, last + 1)) <= shown:
                raise Unusable(f"pages {raw!r} are not pages the run was shown")
            out[row["n"]].append(f"{first}-{last}")
    return out


#: A narrowed file that is not searched: the seat cannot pull, open or render it, or searching it would
#: not fit what is left of the job's cap. Either is named in the reply, never sent whole.
CANNOT_CUT = "cannot_cut"
TOO_LONG = "too_long_to_search"


class Narrower:
    """The narrow items of one select answer, resolved to their pages, inside what the job may still spend.

    ``room`` is what the job may still spend on page runs. Before a file's first run code counts the runs it
    needs (chronology batch units, each at its run ceiling) and does not start one that would not fit:
    nothing is spent on a search that could not finish."""

    def __init__(self, ctx: Ctx, brief: str, room: int) -> None:
        self.ctx, self.brief, self.spent, self.room = ctx, brief, 0, room
        self.counts: dict[str, int] = {}  # each read file's page count, from its own pages

    def _run(self, key: str, reads: list[Any], items: list[dict[str, Any]], shown: set[int]) -> dict[int, list[str]]:
        why = ""
        for attempt in (key, f"{key}:again"):
            text = self.brief + (f"\n\nYour earlier answer could not be used: {why}." if why else "")
            reply = self.ctx.work(
                attempt, text, reads=reads, timeout_s=RUN_TIMEOUT_S, max_cost_micros=PAGES_CEILING_MICROS
            )
            self.spent += int(reply.get("usage_micros") or 0)
            ref = next((f for f in reply.get("files") or [] if f.get("name") == "pages.json"), None)
            try:
                answer = json.loads(self.ctx.kept(ref)) if reply.get("ok") and ref else None
                return ranges_of(answer, items, shown)
            except (Unusable, ValueError) as exc:
                why = str(exc)
        raise Unusable(why)

    def file(self, file_id: str, items: list[dict[str, Any]]) -> tuple[str, dict[int, list[str]]]:
        """Each item's ranges in one file, or why the file is not searched (CANNOT_CUT, TOO_LONG)."""
        got = self.ctx.read("page_text", {"matter": self.ctx.inputs()["matter"], "file": file_id})
        path = got.get("path") if isinstance(got, dict) else None
        pages = pages_of(Path(str(path))) if path else []
        if not pages:
            return CANNOT_CUT, {}
        self.counts[file_id] = pages[-1][0]
        runs = batches(pages)
        # A run asked again costs a second ceiling: the estimate holds room for each run once, and a retry
        # past the room is the runner's cost limit, never a silent overspend.
        need = len(runs) * PAGES_CEILING_MICROS
        if need > self.room:
            return TOO_LONG, {}
        self.room -= need
        found: dict[int, list[str]] = {i["n"]: [] for i in items}
        for k, batch in enumerate(runs):
            reads = _keep_run(self.ctx, items, batch)
            ran = self._run(f"select:pages:{file_id}:{k}", reads, items, {p[0] for p in batch})
            for n, rs in ran.items():
                found[n] += rs
        return "read", found


def resolve(
    ctx: Ctx, items: list[dict[str, Any]], brief: str, room: int
) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
    """The items with every narrow one resolved: found with a cut per range, not_found, or the file named as
    not searched (CANNOT_CUT or TOO_LONG), with the page count of each file read (from its own pages).
    Raises Unusable when a pages run's answer could not be held twice."""
    by_file: dict[str, list[dict[str, Any]]] = {}
    for i in items:
        if i["reason"] == "narrow":
            by_file.setdefault(i["files"][0]["file_id"], []).append(i)
    tool = Narrower(ctx, brief, room)
    resolved: dict[int, dict[str, Any]] = {}
    for file_id, its in by_file.items():
        how, found = tool.file(file_id, its)
        for i in its:
            if how != "read":
                entry = {"file_id": file_id, "pages": "", "unsearched": how}
                resolved[i["n"]] = {**i, "reason": "found", "files": [entry]}
            elif found[i["n"]]:
                cuts = [{"file_id": file_id, "pages": r} for r in dict.fromkeys(found[i["n"]])]
                resolved[i["n"]] = {**i, "reason": "found", "files": cuts}
            else:
                resolved[i["n"]] = {**i, "reason": "not_found", "files": []}
    return [resolved.get(i["n"], i) for i in items], tool.spent, tool.counts
