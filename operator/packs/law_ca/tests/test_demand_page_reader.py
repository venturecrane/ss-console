"""The demand's scanned pages read by the chronology's own page reader (packs/law_ca/demand/steps.py
``transcribe_step``), not by one long session over the whole file: a page the workspace's page store holds is
not read again (no call), each new page is read once, a group of pages per direct call, and the steps after
receive each document's text in the shape they always have ("[p.N]" pages). A page the reader could not read
carries the chronology's mark; a file none of whose pages could be read still stops the job. $0: a stand-in Ctx
and a stub model, every name and sentence invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import visit_steps
from packs.law_ca.demand import job, steps
from packs.law_ca.demand.job import DemandJob
from packs.law_ca.tests import demand_support as ds
from workrunner.api import Done, NeedHelp

CLEAN = {"documents": [{"file": ds.NAMES["demand"], "document_findings": []}]}
#: A second scanned file, every page of it to read ("all"), more pages than one reader run takes.
INTAKE_PAGES = visit_steps.TRANSCRIBE + 3


def _job() -> DemandJob:
    return DemandJob(job.spec(), ds.KIND_DIR)


def _with_intake(tmp: Path) -> None:
    """The made-up lay-out plus a wholly scanned intake form of INTAKE_PAGES pages."""
    folder = ds.lay_out(tmp)
    (folder / "text" / "doc-intake.txt").write_text("".join(f"[p.{n}]\n\n" for n in range(1, INTAKE_PAGES + 1)))
    (folder / "scan" / "doc-intake.pdf").write_bytes(b"%PDF another made up scan")
    laid = json.loads((folder / "laid_out.json").read_text())
    laid["documents"].append(
        {"id": "doc-intake", "name": "Intake form.pdf", "folder": "/Medical/Example Clinic", "kind": "file",
         "pages": INTAKE_PAGES, "transcribe": "all", "text": "text/doc-intake.txt", "source": "scan/doc-intake.pdf"}
    )  # fmt: skip
    (folder / "laid_out.json").write_text(json.dumps(laid))


def _runs() -> dict[str, Any]:
    made = {ds.NAMES["demand"]: ds.good_letter(), "result.json": {"documents": [{"file": ds.NAMES["demand"]}]}}
    read = ds.bills_read()
    return {"bills:1:1": {"bills.json": read}, "bills:1:2": {"bills.json": read}, "draft": made,
            "check": {"check.json": CLEAN}}  # fmt: skip


def _reader(request: dict[str, Any]) -> dict[str, Any]:
    """The stub page reader: each page it is shown, read as "Words of <file> page <n>."."""
    listed = next(
        b["text"] for b in request["messages"][0]["content"] if b["type"] == "text" and "pages.json" in b["text"]
    )
    pages = json.loads(listed.split("\n", 1)[1])
    return ds.transcripts({f"{p['file']}#{p['page']}": f"Words of {p['file']} page {p['page']}." for p in pages})


def _reads(ctx: ds.Ctx) -> list[str]:
    return [k for k in ctx.calls if k.startswith("transcribe")]


def _images(ctx: ds.Ctx) -> int:
    return sum(1 for k in _reads(ctx) for b in ctx.reads_of[k] if b.get("type") == "image")


def test_pages_the_store_holds_are_not_read_again_and_cost_nothing(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ctx.store = {"doc-scan#1": "A page another job already read."}
    out = ds.run_all(ctx, _job())
    assert isinstance(out, Done), out
    assert _reads(ctx) == [], "no reader call: the one scanned page was in the store"
    done = ctx.results["transcribe"]
    assert done["from_store"] == ["doc-scan#1"] and done["transcribed"] == 0 and done["usage_micros"] == 0
    assert ctx.calls == ["bills:1:1", "bills:1:2", "draft", "check"]


def test_new_pages_are_each_read_once_a_group_per_direct_call_beside_the_stored_ones(tmp_path: Path) -> None:
    """A variation the change was not built from: a second file read whole ("all"), longer than one run, with
    some of its pages already in the store."""
    _with_intake(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ctx.direct, ctx.answers = True, {"transcribe:0": _reader, "transcribe:1": _reader}
    ctx.store = {"doc-intake#2": "Stored intake page two.", "doc-intake#7": "Stored intake page seven."}
    assert isinstance(ds.run_all(ctx, _job(), until="wall"), Done)
    new = 1 + INTAKE_PAGES - 2  # the scanned letter's one page and the intake's pages the store lacks
    assert _reads(ctx) == ["transcribe:0", "transcribe:1"], "one direct call per group, no session"
    assert _images(ctx) == new, "each new page shown exactly once; no stored page shown"
    done = ctx.results["transcribe"]
    assert done["transcribed"] == new and done["from_store"] == ["doc-intake#2", "doc-intake#7"]
    assert done["usage_micros"] == 14 and done["failed_pages"] == []
    texts = json.loads(ctx.blobs[done["texts"]["sha256"]])
    assert len(texts) == new + 2 and texts["doc-intake#7"] == "Stored intake page seven."


def test_the_steps_after_receive_each_documents_pages_in_the_shape_they_always_have(tmp_path: Path) -> None:
    _with_intake(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())
    ctx.direct, ctx.answers = True, {"transcribe:0": _reader, "transcribe:1": _reader}
    ctx.store = {"doc-intake#2": "[handwritten]\nStored intake page two."}
    ds.run_all(ctx, _job(), until="wall")
    files = ctx.results["transcribe"]["files"]
    assert sorted(files) == ["doc-intake", "doc-scan"], "one text per scanned document, by its id"
    by_name = {d["name"]: ctx.blobs[d["ref"]["sha256"]].decode() for d in ctx.results["wall"]["docs"]}
    # The page with a text layer kept as it was; the scanned page in its place.
    assert by_name["Scanned page.pdf"] == "[p.1]\nWords of doc-scan page 1.\n[p.2]\nPage two words."
    intake = steps.pages(by_name["Intake form.pdf"])
    assert sorted(intake) == list(range(1, INTAKE_PAGES + 1))
    assert intake[2] == "Stored intake page two.", "the reader's handwriting mark is the store's, not the text's"
    assert intake[INTAKE_PAGES] == f"Words of doc-intake page {INTAKE_PAGES}."
    assert "Intake form.pdf" in ctx.results["wall"]["machine"]


def test_a_page_the_reader_left_out_carries_the_chronologys_mark_and_the_job_goes_on(tmp_path: Path) -> None:
    _with_intake(tmp_path)
    ctx = ds.Ctx(tmp_path, _runs())

    def drops_page_three(request: dict[str, Any]) -> dict[str, Any]:
        got = _reader(request)
        return {"pages": [p for p in got["pages"] if (p["file"], p["page"]) != ("doc-intake", 3)]}

    ctx.direct, ctx.answers = True, {"transcribe:0": drops_page_three, "transcribe:1": _reader}
    assert isinstance(ds.run_all(ctx, _job(), until="wall"), Done)
    assert ctx.results["transcribe"]["failed_pages"] == ["doc-intake#3"]
    intake = next(d for d in ctx.results["wall"]["docs"] if d["name"] == "Intake form.pdf")
    assert steps.pages(ctx.blobs[intake["ref"]["sha256"]].decode())[3] == visit_steps.FAILED_PAGE


def test_a_file_none_of_whose_pages_could_be_read_still_stops_the_job(tmp_path: Path) -> None:
    """The demand's own stop for unreadable records: such a file would be read as blank by the bills and the gap
    audit. Read by sessions here (a workspace without direct calls), the other route."""
    _with_intake(tmp_path)
    runs = _runs()
    every = {f"doc-intake#{n}": f"Intake page {n}." for n in range(1, INTAKE_PAGES + 1)}
    runs["transcribe:0"] = ds.read_by_session({k: v for k, v in every.items() if int(k.split("#")[1]) <= 19})
    runs["transcribe:1"] = ds.read_by_session({k: v for k, v in every.items() if int(k.split("#")[1]) > 19})
    ctx = ds.Ctx(tmp_path, runs)
    out = ds.run_all(ctx, _job())
    assert isinstance(out, NeedHelp) and out.stop_code == steps.WORK_FAILED, out
    assert "no text for 1 of 2 files" in out.tried and ctx.effects == []
    assert _reads(ctx) == ["transcribe:0", "transcribe:1"]


def test_the_route_is_decided_once_at_the_layout_and_a_job_planned_before_it_reads_by_sessions(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    ctx = ds.Ctx(tmp_path, {"transcribe:0": ds.read_by_session({"doc-scan#1": "Read by a session."})})
    ctx.direct = True
    ds.run_all(ctx, _job(), until="library")
    assert ctx.results["layout"]["calls"] == "direct"
    ctx.results["layout"] = {k: v for k, v in ctx.results["layout"].items() if k not in ("calls", "briefs")}
    assert isinstance(steps.transcribe_step(ctx), Done)
    assert ctx.calls == ["transcribe:0"] and "transcribe:0" in ctx.briefs, "an agent session, not a direct call"
