"""The request planner's capped read of scanned pleading pages (PR #4611, design D (a)).

WHY. A $0 check on two real matters (2026-12-13): the seat's page store filled 2 of 26 blank pleading pages,
0 of 9 on the first matter, and every complaint scan stayed blank, so the planner took its caption from a
paper with a layer that was not the complaint. The cheap sources come first (the text layer, the seat's store,
the workspace's store: workrunner_adapters/doc_pages ``transcribed`` and order_pages ``chained``); this module
pays only for what they leave:

* which pages (``wanted``): only pages of the chosen pleadings (papers.py ``CLASSES``: the complaint and its
  amendments, Doe amendments, dismissals, cross-complaints), the complaint first, and in each file only the
  first ``HEAD`` pages and the last (the caption, the filing stamp, the parties' paragraphs, the signature).
  A dismissal's first page with a layer but no filed mark is among them: its stamp may be only an image
  (doc_pages ``thin_pages``, records_contract.order_rules ``unstamped_dismissal``).
  A page is read only when it has no usable text layer (``no_layer`` from the doorway: none, or one too thin
  to be its words, records_contract.order_rules ``layer_thin``) and no store filled it (``filled``).
* how much: at most ``MAX_PAGES`` a job, in one run, ``CEILING_MICROS`` at most, on the order step's model.
  The run reserves its ceiling against the job's cap: when the room left is short (``CostLimitReached``),
  nothing is read and nothing is held for it. Every page not read is counted (``PageReads.unread``, the
  order's ``unread_pages``), never a hold by itself.
* what comes of it: each reading is merged into the page's text (a blank page is the reading; a thin page is
  its layer and the reading), and kept in the workspace's page store under the matter (the doorway's read
  ``keep_pages``), so the draft step's own file text and every later job read it for nothing. A party read only
  from a machine-read page that matches no party record carries ``MACHINE_NOTE`` (``machine``).

Pages are cut by code (the doorway's ``cut_pages``), never by the agent. No rule names a party, a matter or a
document; the basis is about 5 cents a page (chronology/common.py), not yet measured on pleadings.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.work_order import papers
from workrunner.api import CostLimitReached

#: The most pages one job reads.
MAX_PAGES = 20
#: In each file, the first this many pages, and its last.
HEAD = 6
#: The run's ceiling: $2.
CEILING_MICROS = 2_000_000
RUN_TIMEOUT_S = 1800
RUN = "pages"
OUT = "pages_read.json"
BRIEF = Path(__file__).resolve().parent / "briefs" / "pages_v1.txt"
#: The store's method for this read (12 hex): a page another way is another method.
METHOD = hashlib.sha256(b"workspace work_order page read v1").hexdigest()[:12]
#: The doorway's read that keeps the readings in the workspace's page store.
KEEP = "keep_pages"
#: The note line for a party read only from a machine-read page that matches no party record.
MACHINE_NOTE = "{name}: name read from a scanned page; confirm the spelling."
ROOM_SHORT = "room_short"


@dataclass
class PageReads:
    """What the read did: the pages read per file (machine-read), how many wanted pages stay unread, what it
    cost, and why it read nothing when it did not (``ROOM_SHORT``, or None)."""

    read: dict[str, list[int]] = field(default_factory=dict)
    #: The pages whose text is a reading a page store already held (doc_pages ``file_text``'s ``filled``: this job's
    #: own reading kept on an earlier pass, or any lane's): machine-read too, whichever pass reads them.
    stored: dict[str, list[int]] = field(default_factory=dict)
    unread: int = 0
    cost_micros: int = 0
    skipped: str | None = None


def wanted(opened: papers.Opened, classes: dict[str, str]) -> tuple[list[tuple[str, int]], int]:
    """The pages to read (module doc), best first, at most ``MAX_PAGES``; and how many more are wanted and cut.
    ``classes``: each file id's class (papers ``chosen``)."""
    rank = {k: i for i, k in enumerate(papers.CLASSES)}
    files = sorted((fid for fid in opened.pages if classes.get(fid) in rank), key=lambda f: rank[classes[f]])
    out: list[tuple[str, int]] = []
    for fid in files:
        pages = opened.pages[fid]
        allowed = set(range(1, min(HEAD, len(pages)) + 1)) | {len(pages)}
        filled = set(opened.filled.get(fid, []))
        for n in sorted(set(opened.no_layer.get(fid, [])) & allowed - filled):
            if 1 <= n <= len(pages):
                out.append((fid, n))
    return out[:MAX_PAGES], max(0, len(out) - MAX_PAGES)


def _readings(value: Any, asked: list[tuple[str, int]]) -> dict[tuple[str, int], str]:
    """Each asked page's reading from the run's file: an entry ``{"n", "text"}`` per page, text not empty."""
    rows = value.get("pages") if isinstance(value, dict) else None
    out: dict[tuple[str, int], str] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or type(row.get("n")) is not int or not isinstance(row.get("text"), str):
            continue
        n, text = row["n"], row["text"].strip()
        if 1 <= n <= len(asked) and text:
            out[asked[n - 1]] = text
    return out


def _merge(opened: papers.Opened, fid: str, n: int, text: str) -> None:
    """A reading into its page: a blank page is the reading, a thin one its layer and the reading; the file's
    bytes and sha256 follow, so a cite is checked against the text the read was given."""
    pages = opened.pages[fid]
    layer = pages[n - 1].rstrip()
    pages[n - 1] = f"{layer}\n{text}" if layer else text
    data = "\f".join(pages).encode("utf-8")
    opened.data[fid], opened.sha256[fid] = data, hashlib.sha256(data).hexdigest()


def read(ctx: Any, matter: str, opened: papers.Opened, classes: dict[str, str]) -> PageReads:
    """Read the pages no source filled (module doc), merge them into ``opened`` and keep them; never a hold."""
    asked, over = wanted(opened, classes)
    stored = {fid: list(pages) for fid, pages in opened.filled.items() if pages}
    if not asked:
        return PageReads(stored=stored, unread=over)
    manifest = [{"n": i, "file": fid, "page": n} for i, (fid, n) in enumerate(asked, 1)]
    pieces: list[dict[str, Any]] = []
    for fid, n in asked:
        if pieces and pieces[-1]["file"] == fid:
            pieces[-1]["pages"].append(n)
        else:
            pieces.append({"file": fid, "pages": [n]})
    reads = [
        {"source": "cut_pages", "query": {"matter": matter, "pieces": pieces}, "as": "pages.pdf"},
        common.ref(common.keep_json(ctx, "pages.json", [{"n": m["n"]} for m in manifest]), "pages.json"),
    ]
    try:
        reply = ctx.work(RUN, BRIEF.read_text(encoding="utf-8"), reads=reads, timeout_s=RUN_TIMEOUT_S,
                         max_cost_micros=CEILING_MICROS)  # fmt: skip
    except CostLimitReached:
        return PageReads(stored=stored, unread=len(asked) + over, skipped=ROOM_SHORT)
    got = _readings(common.json_out(ctx, reply, OUT), asked)
    done: dict[str, list[int]] = {}
    for (fid, n), text in got.items():
        _merge(opened, fid, n, text)
        done.setdefault(fid, []).append(n)
    if got:
        keep = [{"file": fid, "page": n, "text": text} for (fid, n), text in got.items()]
        try:
            ctx.read(KEEP, {"matter": matter, "method": METHOD, "readings": keep})
        except KeyError:
            pass  # a doorway with no workspace store: the readings serve this job only
    return PageReads(read=done, stored=stored, unread=len(asked) - len(got) + over, cost_micros=common.usage(reply))


def machine(cite: Any, reads: PageReads) -> bool:
    """Whether a cite ``{"file_id", "page"}`` is on a machine-read page: one this pass read, or one whose text is a
    reading a store held (``stored``). The source is the page's, not the pass's: the order step's second pass
    after the one question finds its own earlier reading in the store and still carries the spelling note."""
    if not isinstance(cite, dict):
        return False
    fid, page = str(cite.get("file_id")), cite.get("page")
    return page in reads.read.get(fid, []) or page in reads.stored.get(fid, [])


def summary(reads: PageReads) -> dict[str, Any]:
    """The order's record of the read: pages read by machine, pages left unread, cost, a skip's reason."""
    return {"machine_pages": sum(len(v) for v in reads.read.values()), "unread_pages": reads.unread,
            "cost_micros": reads.cost_micros, "skipped": reads.skipped}  # fmt: skip


__all__ = [
    "CEILING_MICROS",
    "HEAD",
    "KEEP",
    "MACHINE_NOTE",
    "MAX_PAGES",
    "METHOD",
    "PageReads",
    "machine",
    "read",
    "summary",
    "wanted",
]
