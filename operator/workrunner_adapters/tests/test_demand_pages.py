"""The demand's scanned pages through the workspace's real page store (demand_pages.py): a page one demand read
is kept under its file's sha256, and the next job, of this lane or another, reads it from the store instead of
paying; a page another lane already read costs the demand nothing. Each page's picture is rendered once, by
the one renderer. Every file, name and text is invented; nothing is paid.

Needs the jobs runner's page store: it runs in the jobs venv (the workflow's jobs-venv list) and skips elsewhere.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("jobs.matter.store", reason="the jobs runner's own venv")

from packs.law_ca.demand import job, steps
from packs.law_ca.tests import demand_support as ds
from workrunner.api import Done
from workrunner_adapters import chron_page_store as PS
from workrunner_adapters import chron_records
from workrunner_adapters import demand_pages

MATTER_ID = "0a0b0c0d-0e0f-4101-8202-030405060708"


class Tools:
    """The renderer stood in: each render writes a made-up picture and is counted."""

    def __init__(self) -> None:
        self.renders: list[int] = []

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        self.renders.append(page)
        dest.write_bytes(f"picture of page {page}".encode())


class StoreCtx(ds.Ctx):
    """The stand-in Ctx whose page reads go through the demand doorway's own serve, over a real page store."""

    def __init__(self, tmp: Path, runs: dict[str, Any], store: Any, tools: Tools) -> None:
        super().__init__(tmp, runs)
        self.page_store, self.tools = store, tools

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target in demand_pages.TARGETS:
            self.asked.append((target, dict(query)))
            return demand_pages.serve(target, query, self.folder, self.tmp / "cuts", self.tools, self.page_store)
        return super().read(target, query)


def _sha(tmp: Path) -> str:
    return hashlib.sha256((tmp / "layout" / "scan" / "doc-scan.pdf").read_bytes()).hexdigest()


def _transcribe(ctx: StoreCtx) -> Any:
    ds.run_all(ctx, job.DemandJob(job.spec(), ds.KIND_DIR), until="library")
    return steps.transcribe_step(ctx)


def test_a_page_one_demand_read_is_kept_and_the_next_job_reads_it_for_nothing(tmp_path: Path) -> None:
    ds.lay_out(tmp_path)
    store, tools = PS.open_store(tmp_path / "store", lane="demand"), Tools()
    first = StoreCtx(
        tmp_path, {"transcribe:0": ds.read_by_session({"doc-scan#1": "Scanned letter words."})}, store, tools
    )
    out = _transcribe(first)
    assert isinstance(out, Done) and first.calls == ["transcribe:0"] and tools.renders == [1]
    texts = json.loads(first.blobs[out.result["texts"]["sha256"]])
    assert demand_pages.keep(out.result, texts, tmp_path / "layout", MATTER_ID, store) == 1
    page = json.loads((tmp_path / "store" / "pages" / _sha(tmp_path) / PS.METHOD / "1.json").read_text())
    assert page == {"text": "HANDWRITING: no\nScanned letter words.", "matter_ids": [MATTER_ID]}
    # The next job: the same bytes, a fresh store handle, no reader run and no picture made.
    second = StoreCtx(tmp_path, {}, PS.open_store(tmp_path / "store", lane="demand"), tools)
    again = _transcribe(second)
    assert isinstance(again, Done) and second.calls == [] and tools.renders == [1]
    assert again.result["from_store"] == ["doc-scan#1"] and again.result["usage_micros"] == 0
    # Kept again, nothing is written: a page read from the store is never put back.
    texts2 = json.loads(second.blobs[again.result["texts"]["sha256"]])
    assert demand_pages.keep(again.result, texts2, tmp_path / "layout", MATTER_ID, store) == 0


def test_a_page_another_lane_read_costs_the_demand_nothing(tmp_path: Path) -> None:
    """A variation the change was not built from: the page was read by another lane, another method."""
    ds.lay_out(tmp_path)
    store = PS.open_store(tmp_path / "store", lane="chronology")
    assert store.put(
        _sha(tmp_path), 1, "abcdef012345", "HANDWRITING: yes\nA note by hand.", "M-9", stop_reason="end_turn"
    )
    ctx = StoreCtx(tmp_path, {}, PS.open_store(tmp_path / "store", lane="demand"), Tools())
    out = _transcribe(ctx)
    assert isinstance(out, Done) and ctx.calls == [] and ctx.tools.renders == []
    assert ctx.blobs[out.result["files"]["doc-scan"]["sha256"]] == b"[p.1]\nA note by hand."


def test_a_failed_page_is_never_kept(tmp_path: Path) -> None:
    ds.lay_out(tmp_path, documents=[
        {"id": "doc-scan", "name": "Scanned page.pdf", "folder": "/Correspondence", "kind": "file", "pages": 2,
         "transcribe": "all", "text": "text/doc-scan.txt", "source": "scan/doc-scan.pdf"}])  # fmt: skip
    store = PS.open_store(tmp_path / "store", lane="demand")
    ctx = StoreCtx(tmp_path, {"transcribe:0": ds.read_by_session({"doc-scan#2": "Page two read."})}, store, Tools())
    out = _transcribe(ctx)
    assert isinstance(out, Done) and out.result["failed_pages"] == ["doc-scan#1"]
    texts = json.loads(ctx.blobs[out.result["texts"]["sha256"]])
    assert demand_pages.keep(out.result, texts, tmp_path / "layout", MATTER_ID, store) == 1
    assert not (tmp_path / "store" / "pages" / _sha(tmp_path) / PS.METHOD / "1.json").exists()


def test_only_a_scanned_document_of_the_layout_is_served_and_a_photo_is_itself(tmp_path: Path) -> None:
    folder = ds.lay_out(tmp_path)
    (folder / "scan" / "doc-photo.png").write_bytes(b"made up photo")
    laid = json.loads((folder / "laid_out.json").read_text())
    laid["documents"].append({"id": "doc-photo", "name": "Photo.png", "folder": "/Photos", "kind": "file", "pages": 1,
                              "transcribe": "all", "source": "scan/doc-photo.png"})  # fmt: skip
    (folder / "laid_out.json").write_text(json.dumps(laid))
    tools = Tools()

    def serve(q: dict[str, Any]) -> Any:
        return demand_pages.serve("page_image", {"matter": "100001", **q}, folder, tmp_path / "cuts", tools, None)

    assert serve({"file": "doc-photo", "page": 1}) == {"path": str(folder / "scan" / "doc-photo.png")}
    with pytest.raises(KeyError):
        serve({"file": "doc-bill", "page": 1})  # a document with a text layer is never shown as a picture
    with pytest.raises(KeyError):
        serve({"file": "doc-scan", "page": 3})
    first, second = serve({"file": "doc-scan", "page": 2}), serve({"file": "doc-scan", "page": 2})
    assert first == second and tools.renders == [2], "rendered once, then the kept picture"
    got = demand_pages.serve(
        "stored_pages", {"matter": "100001", "pages": [["doc-scan", 1]]}, folder, tmp_path, tools, None
    )
    assert got == {"pages": {}}, "no store here: every page is read, as before"


def _fax(tmp: Path, name: str) -> Path:
    """The made-up lay-out plus a faxed page saved as a TIFF (preflight marks a picture "all")."""
    image = pytest.importorskip("PIL.Image", reason="the jobs venv's picture library")
    folder = ds.lay_out(tmp)
    image.new("L", (300, 400), 230).save(folder / "scan" / name)
    laid = json.loads((folder / "laid_out.json").read_text())
    laid["documents"].append({"id": "doc-fax", "name": f"Fax{Path(name).suffix}", "folder": "/Medical",
                              "kind": "file", "pages": 1, "transcribe": "all", "source": f"scan/{name}"})  # fmt: skip
    (folder / "laid_out.json").write_text(json.dumps(laid))
    return folder


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler-utils, as the workspace has it")
def test_a_faxed_tiff_page_is_rendered_by_the_one_renderer_not_refused_for_its_type(tmp_path: Path) -> None:
    """A TIFF is a picture preflight sends to be read but no model call takes as it is: before the fix the
    renderer refused it (pdftoppm reads PDFs) and the page, so the file, so the job, failed."""
    folder = _fax(tmp_path, "doc-fax.tif")
    got = demand_pages.serve("page_image", {"matter": "100001", "file": "doc-fax", "page": 1}, folder,
                             tmp_path / "cuts", chron_records.Poppler(), None)  # fmt: skip
    shown = Path(got["path"])
    assert shown.suffix == ".jpg" and shown.read_bytes()[:3] == b"\xff\xd8\xff", "a JPEG a direct call takes"


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler-utils, as the workspace has it")
def test_a_tiff_fax_is_read_by_the_page_reader_and_the_job_goes_on(tmp_path: Path) -> None:
    """A variation: ``.tiff`` spelled long, through the transcribe step itself, the real renderer."""
    _fax(tmp_path, "doc-fax.tiff")
    store = PS.open_store(tmp_path / "store", lane="demand")
    read = ds.read_by_session({"doc-scan#1": "Scanned letter words.", "doc-fax#1": "Faxed record words."})
    ctx = StoreCtx(tmp_path, {"transcribe:0": read}, store, chron_records.Poppler())  # type: ignore[arg-type]
    out = _transcribe(ctx)
    assert isinstance(out, Done), out
    assert out.result["failed_pages"] == []
    assert ctx.blobs[out.result["files"]["doc-fax"]["sha256"]] == b"[p.1]\nFaxed record words."
