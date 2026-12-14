"""The planner's capped read of scanned pleading pages (packs/law_ca/work_order/page_read.py).

Nothing is paid: the reader is a fake that answers each page it is given. Every name invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.work_order import page_read, papers
from workrunner.api import CostLimitReached
from workrunner_adapters import doc_pages, order_pages
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_pdf

BODY = (
    "4. Defendant DANA ROE was operating a truck owned by Defendant ROE HAULING, INC. at the time of the collision, "
    "and each defendant is responsible in some manner for the events and happenings herein referred to."
)
CAPTION = "PAT QUILL, Plaintiff, v. DANA ROE; ROE HAULING, INC.; LEE PARK; and DOES 1 through 50, Defendants."
HEADER = "SUPERIOR COURT OF CALIFORNIA COUNTY OF EXAMPLE FIRST AMENDED COMPLAINT"


class FakeCtx:
    """The runner as page_read sees it: keep, kept, work (a fake reader) and the doorway's reads."""

    def __init__(self, tmp: Path, files: dict[str, Path], store: Path, room: bool = True) -> None:
        self.tmp, self.files, self.store, self.room = tmp, files, store, room
        self.kept_files: dict[str, bytes] = {}
        self.runs: list[dict[str, Any]] = []
        self.keeps: list[dict[str, Any]] = []

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.kept_files[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.kept_files[ref["sha256"]]

    def work(self, key: str, brief: str, *, reads: list[Any], timeout_s: int, max_cost_micros: int) -> dict[str, Any]:
        if not self.room:
            raise CostLimitReached("no room")
        cut, listed = reads[0], json.loads(self.kept(reads[1]))
        self.runs.append({"key": key, "pieces": cut["query"]["pieces"], "ceiling": max_cost_micros})
        assert "pages_read.json" in brief and len(listed) <= page_read.MAX_PAGES
        out = {"pages": [{"n": e["n"], "text": f"{CAPTION} read {e['n']}"} for e in listed]}
        ref = self.keep("pages_read.json", json.dumps(out).encode())
        return {"ok": True, "files": [ref], "usage_micros": 50_000 * len(listed)}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        assert target == page_read.KEEP
        self.keeps.append(query)
        return order_pages.keep(query, self.files, "m-7", self.store, lambda p: doc_pages.forget(p, self.tmp / "text"))


def _files(tmp: Path, specs: dict[str, list[str]]) -> dict[str, Path]:
    out = {}
    for fid, pages in specs.items():
        p = tmp / f"{fid}.pdf"
        p.write_bytes(fake_pdf(*pages))
        out[fid] = p
    return out


def _opened(tmp: Path, files: dict[str, Path], store: Path | None) -> papers.Opened:
    held = order_pages.chained(None, store) if store is not None else None
    held = held if held is not None and held.on else None

    def read(fid: str) -> dict[str, Any]:
        return doc_pages.serve(
            "file_text", {"file": files[fid].name}, {"matter_files": tmp}, tmp / "text", FakeTools(), held
        )

    return papers.open_distinct(list(files), read)


def test_store_first_then_pay_never_past_twenty(tmp_path: Path) -> None:
    store = tmp_path / "store"
    store.mkdir()
    specs = {
        "amend": [""] * 10,                       # an amendment: 6 head pages and the last
        "comp": [""] * 30,                        # the complaint: read first
        "dism": ["", BODY],                       # a dismissal: its blank page only
        "cross": [""] * 9,                        # a cross-complaint: its last page cut for the cap
        "letter": [""] * 3,                       # not a pleading: never paid for
    }  # fmt: skip
    files = _files(tmp_path, specs)
    classes = {"comp": papers.COMPLAINT, "amend": papers.AMENDMENT, "dism": papers.DISMISSAL, "cross": papers.CROSS}
    # The seat's store already read the complaint's first page: never paid for again.
    from workrunner_adapters.tests.test_doc_pages import stored

    stored(store, files["comp"].read_bytes(), 1, f"HANDWRITING: no\n{CAPTION}")
    opened = _opened(tmp_path, files, store)
    assert opened.pages["comp"][0] == CAPTION
    asked, over = page_read.wanted(opened, classes)
    assert len(asked) == page_read.MAX_PAGES and asked[0] == ("comp", 2)
    assert [n for f, n in asked if f == "comp"] == [2, 3, 4, 5, 6, 30]
    assert not any(f == "letter" for f, _ in asked)
    assert over == 1 and asked[-1] == ("cross", 6)  # complaint 6, amendment 7, dismissal 1, cross 6 of 7
    ctx = FakeCtx(tmp_path, files, store)
    got = page_read.read(ctx, "M-7", opened, classes)
    assert len(ctx.runs) == 1 and ctx.runs[0]["ceiling"] == page_read.CEILING_MICROS
    assert sum(len(p["pages"]) for p in ctx.runs[0]["pieces"]) == page_read.MAX_PAGES
    assert got.unread == over and got.skipped is None and got.cost_micros == 50_000 * page_read.MAX_PAGES
    assert opened.pages["comp"][1].startswith(CAPTION) and page_read.machine({"file_id": "comp", "page": 2}, got)
    # The store's reading is a machine's transcription too (any lane's, or this job's own on an earlier pass), so a
    # party read only from it still asks for its spelling (addendum B3: the page's source, not this pass's).
    assert page_read.machine({"file_id": "comp", "page": 1}, got)
    assert not page_read.machine({"file_id": "letter", "page": 1}, got)  # a page no machine read
    assert opened.sha256["comp"] == hashlib.sha256(opened.data["comp"]).hexdigest()


def test_a_kept_reading_means_the_next_job_pays_nothing(tmp_path: Path) -> None:
    store = tmp_path / "store"
    store.mkdir()
    files = _files(tmp_path, {"comp": ["", BODY]})
    classes = {"comp": papers.COMPLAINT}
    first = _opened(tmp_path, files, store)
    ctx = FakeCtx(tmp_path, files, store)
    got = page_read.read(ctx, "M-7", first, classes)
    assert got.read == {"comp": [1]} and ctx.keeps and ctx.keeps[0]["method"] == page_read.METHOD
    # The next job (and this job's draft: its kept text was dropped) reads the page from the store.
    nxt = _opened(tmp_path, files, store)
    assert nxt.pages["comp"][0] == f"{CAPTION} read 1"
    again = FakeCtx(tmp_path, files, store)
    assert page_read.read(again, "M-7", nxt, classes).read == {} and again.runs == []


def test_short_room_skips_the_read_and_holds_nothing(tmp_path: Path) -> None:
    files = _files(tmp_path, {"comp": ["", "", BODY]})
    opened = _opened(tmp_path, files, None)
    ctx = FakeCtx(tmp_path, files, tmp_path, room=False)
    got = page_read.read(ctx, "M-7", opened, {"comp": papers.COMPLAINT})
    assert got.skipped == page_read.ROOM_SHORT and got.unread == 2 and got.read == {}
    assert opened.pages["comp"][:2] == ["", ""] and ctx.keeps == []
    assert page_read.summary(got)["unread_pages"] == 2


def test_a_thin_layer_page_is_read_and_keeps_its_layer(tmp_path: Path) -> None:
    """The thin-layer variation: a page whose layer is only a scan's printed header is paid for like a blank
    one, and its text is the layer and the reading; a page with a real layer is never paid for."""
    files = _files(tmp_path, {"amend": [HEADER, BODY]})
    opened = _opened(tmp_path, files, None)
    assert opened.no_layer["amend"] == [1]
    ctx = FakeCtx(tmp_path, files, tmp_path / "nostore")
    page_read.read(ctx, "M-7", opened, {"amend": papers.AMENDMENT})
    assert ctx.runs[0]["pieces"] == [{"file": "amend", "pages": [1]}]
    assert opened.pages["amend"][0] == f"{HEADER}\n{CAPTION} read 1" and opened.pages["amend"][1] == BODY


@pytest.mark.parametrize("value", [None, {"pages": "x"}, {"pages": [{"n": 9, "text": "x"}, {"n": 1, "text": " "}]}])
def test_a_reading_the_run_did_not_give_stays_unread(value: Any) -> None:
    assert page_read._readings(value, [("f", 1)]) == {}


def test_a_dismissals_first_page_with_no_filed_mark_is_read_for_its_stamp(tmp_path: Path) -> None:
    """An e-filed request for dismissal whose stamp is only an image: its first page has a layer and no filed
    mark, so it is read within the cap (its text the layer and the reading); one whose layer shows the stamp is
    never paid for."""
    form = "REQUEST FOR DISMISSAL. Please dismiss this action as to defendant LEE PARK only. " + BODY
    stamped = "ENDORSED FILED Superior Court 10/02/2026. " + form
    files = _files(tmp_path, {"dism": [form, BODY], "dism2": [stamped, BODY]})
    opened = _opened(tmp_path, files, None)
    ctx = FakeCtx(tmp_path, files, tmp_path / "nostore")
    page_read.read(ctx, "M-7", opened, {"dism": papers.DISMISSAL, "dism2": papers.DISMISSAL})
    assert ctx.runs[0]["pieces"] == [{"file": "dism", "pages": [1]}]
    assert opened.pages["dism"][0].startswith(form) and opened.pages["dism2"][0] == stamped


class _NoRun:
    """A runner that must not be asked to pay: every page is already a store's reading."""

    def work(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("no page should be read again")


@pytest.mark.parametrize("passes", [1, 2])
def test_a_machine_read_page_is_machine_read_on_every_pass(passes: int) -> None:
    """Addendum B3: whether a page is machine-read is the page's source, not the pass's. The order step's second
    pass (after the one question, or a later job) finds its own earlier reading in the store ('filled'): nothing
    is read again, and the party read only from that page still asks for its spelling. FALSIFIER: judge it by the
    pages this pass read and the second pass drops the note."""
    from packs.law_ca.work_order import job as work_order

    opened = papers.Opened()
    opened.pages["f1"] = ["DEFENDANT JOHM EXAMPLE", "body", "end"]
    opened.sha256["f1"], opened.data["f1"] = "0" * 64, b""
    opened.no_layer["f1"] = [1]
    opened.filled["f1"] = [1]  # the workspace store holds the reading the first pass paid for
    reads = page_read.read(_NoRun(), "M-1", opened, {"f1": papers.CLASSES[0]})
    for _ in range(passes):
        made = {"parties": [{"name_as_printed": "JOHM EXAMPLE", "source": {"file_id": "f1", "page": 1}}]}
        work_order._machine_read(made, reads, ["JOHN EXAMPLE"])
        assert made["parties"][0]["source"]["machine"] is True
        assert made["notes"] == [page_read.MACHINE_NOTE.format(name="JOHM EXAMPLE")]
    layer = {"parties": [{"name_as_printed": "JOHM EXAMPLE", "source": {"file_id": "f1", "page": 2}}]}
    work_order._machine_read(layer, reads, ["JOHN EXAMPLE"])
    assert layer["parties"][0]["source"]["machine"] is False and "notes" not in layer  # a text layer page: no note
