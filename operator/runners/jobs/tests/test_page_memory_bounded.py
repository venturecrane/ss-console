"""Reading a scan holds a few page pictures at a time, never the whole file.

WHY (2026-12-09): the firm's demand job was killed by its 3 GB memory cap
while transcribing a pooled scan: every queued page was rendered to a base64
picture before the first was read, and all were held to the last. The same
shape was in the chronology's page reading and its billing reading. Each test
here reads a synthetic scan of many distinct noisy pages (each picture a
megabyte or so) and measures the peak of what Python holds while the stage
runs: it must stay a small number of pages, whatever the page count. All
content is invented.
"""

from __future__ import annotations

import json
import os
import threading
import tracemalloc
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs import llm
from jobs.demand import transcribe
from jobs.stages import billing as billing_stage, page_images, vision as vision_stage
from test_paid_stages import Scripted, _billing_docs, _msg, _seed_scan, _sr

PAGES = 40


def _noise_scan(pages: int = PAGES) -> bytes:
    """``pages`` scanned pages, each a different picture of noise (a scan's
    worst case for PNG size, and never two alike)."""
    import pymupdf

    doc = pymupdf.open()
    for _ in range(pages):
        pix = pymupdf.Pixmap(pymupdf.csRGB, 360, 360, os.urandom(360 * 360 * 3), False)
        page = doc.new_page(width=260, height=260)
        page.insert_image(page.rect, pixmap=pix)
    data = doc.tobytes(deflate=True)
    doc.close()
    return data


def _one_page_b64(path: Path) -> int:
    import pymupdf

    with pymupdf.open(path) as doc:
        return len(vision_stage.render_page(doc[0], lambda _m: None, "x", 1))


def _peak(fn) -> int:
    tracemalloc.start()
    try:
        fn()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


# ---- the demand lane's transcribe -------------------------------------------------
class _Live:
    """A doorway that reads every page live, a little slowly, so the workers fill."""

    batch_stages: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self.calls = 0
        self.lock = threading.Lock()

    def call(self, stage: str, **kw: Any) -> Any:
        with self.lock:
            self.calls += 1
        threading.Event().wait(0.005)
        return NS(text="HANDWRITING: no\nInvented page text.", stop_reason="end_turn")


class _Queued:
    """A doorway whose batch queue answers every page at once."""

    batch_stages = frozenset({"vision"})

    def __init__(self) -> None:
        self.sizes: list[int] = []

    def batch_call(self, stage: str, items: list, landed, **kw: Any) -> Any:
        self.sizes.append(len(items))
        for it in items:
            landed(it, NS(text="HANDWRITING: no\nInvented page text.", stop_reason="end_turn"), None)
        return NS(timed_out=[])


def _demand_data(tmp_path: Path) -> tuple[Path, Path]:
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    src = tmp_path / "pooled scan.pdf"
    src.write_bytes(_noise_scan())
    text = data / "text" / "d1.txt"
    text.write_text("", encoding="utf-8")
    row = {
        "id": "d1",
        "name": "Example pooled scan",
        "source_path": str(src),
        "pages": PAGES,
        "transcribe": "all",
        "text_path": str(text),
    }
    (data / "extracted.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    return data, src


def test_demand_transcribe_live_holds_a_few_pages_not_the_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    data, src = _demand_data(tmp_path)
    page = _one_page_b64(src)
    doorway = _Live()
    peak = _peak(lambda: transcribe.run(data, doorway, "model-x", lambda _m: None, 4))
    assert doorway.calls == PAGES
    assert page * PAGES > 30_000_000, "the scan is not large enough to show the shape"
    assert peak < 10 * page, f"held {peak / page:.1f} pages' pictures at once (page {page:,} bytes)"
    text = (data / "text" / "d1.txt").read_text(encoding="utf-8")
    assert text.count("(machine transcription)") == PAGES


def test_demand_transcribe_queued_holds_one_group(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    data, src = _demand_data(tmp_path)
    page = _one_page_b64(src)
    monkeypatch.setattr(page_images, "GROUP_B64_BUDGET", 5 * page)
    doorway = _Queued()
    peak = _peak(lambda: transcribe.run(data, doorway, "model-x", lambda _m: None, 4))
    assert sum(doorway.sizes) == PAGES and len(doorway.sizes) > 1
    assert peak < 12 * page, f"held {peak / page:.1f} pages' pictures at once (page {page:,} bytes)"


def test_demand_twins_found_one_page_at_a_time_are_read_once(tmp_path: Path, monkeypatch) -> None:
    """A page whose image repeats an earlier one is written from its reading,
    whether that reading landed before or after the repeat was rendered."""
    import pymupdf

    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    doc = pymupdf.open()
    for shade in (200, 90, 200, 200, 90):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
        pix.clear_with(shade)
        doc.new_page().insert_image(pymupdf.Rect(72, 72, 300, 300), pixmap=pix)
    src = tmp_path / "s.pdf"
    src.write_bytes(doc.tobytes())
    doc.close()
    text = data / "text" / "d1.txt"
    text.write_text("", encoding="utf-8")
    row = {"id": "d1", "name": "Scan", "source_path": str(src), "pages": 5, "transcribe": "all", "text_path": str(text)}
    (data / "extracted.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    doorway = _Live()
    transcribe.run(data, doorway, "model-x", lambda _m: None, 2)
    assert doorway.calls == 2
    read = [json.loads(x) for x in (data / "partial" / "d1.jsonl").read_text().splitlines()]
    assert sorted(x["page"] for x in read) == [1, 2, 3, 4, 5]
    rec = json.loads((data / "repeated-pages.json").read_text())["scanned"]
    assert sorted((x["page"], x["first_page"]) for x in rec["repeats"]) == [(3, 1), (4, 1), (5, 2)]


# ---- the chronology's page reading -----------------------------------------------
class _Counting:
    """A client that answers every call and keeps a count, never the request
    (``Scripted`` keeps every request, pictures included)."""

    def __init__(self, text: str) -> None:
        self.text, self.calls = text, 0
        self.lock = threading.Lock()
        self.messages = NS(create=self._create, batches=None)

    def _create(self, **params: Any) -> Any:
        with self.lock:
            self.calls += 1
        threading.Event().wait(0.002)
        return _msg(self.text)


def test_chronology_vision_holds_a_few_pages_not_the_file(
    job_dir: Path, firm_config_path: Path, data_root: Path, monkeypatch
) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    client = _Counting("HANDWRITING: no\nInvented page text.")
    sr = _sr(job_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"s1": ("example pooled scan.pdf", _noise_scan())})
    page = _one_page_b64(sr.slug_dir / "raw" / "s1.pdf")
    peak = _peak(lambda: vision_stage.run(sr))
    assert client.calls == PAGES
    assert peak < 2 * vision_stage.VISION_WORKERS * page, f"held {peak / page:.1f} pages' pictures at once"


def test_chronology_vision_queued_holds_one_group(
    job_dir: Path, firm_config_path: Path, data_root: Path, monkeypatch
) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    client = Scripted(lambda p: _msg("unused"))
    sr = _sr(job_dir, firm_config_path, data_root, client)
    _seed_scan(sr, {"s1": ("example pooled scan.pdf", _noise_scan())})
    page = _one_page_b64(sr.slug_dir / "raw" / "s1.pdf")
    monkeypatch.setattr(page_images, "GROUP_B64_BUDGET", 5 * page)
    sizes: list[int] = []

    def batch_call(stage, items, on_result, **kw):
        sizes.append(len(items))
        for it in items:
            on_result(it, NS(text="HANDWRITING: no\nInvented.", stop_reason="end_turn"), None)
        return llm.BatchSummary(ok=[it.custom_id for it in items])

    monkeypatch.setattr(sr.doorway, "batch_stages", frozenset({"vision"}))
    monkeypatch.setattr(sr.doorway, "batch_call", batch_call)
    peak = _peak(lambda: vision_stage.run(sr))
    assert sum(sizes) == PAGES and len(sizes) > 1
    assert peak < 12 * page, f"held {peak / page:.1f} pages' pictures at once"


# ---- the chronology's billing reading ----------------------------------------------
BILL = json.dumps({"doc_type": "MEDICAL_BILL", "provider": "Example Clinic", "printed_totals": [], "line_items": []})


def test_billing_live_holds_a_few_ranges_not_the_document(
    job_dir: Path, firm_config_path: Path, data_root: Path, monkeypatch
) -> None:
    client = _Counting(BILL)
    sr = _sr(job_dir, firm_config_path, data_root, client)
    _billing_docs(sr, {"Example pooled bill": _noise_scan()})
    import base64

    import pymupdf

    with pymupdf.open(sr.slug_dir / "raw" / "Example pooled bill.pdf") as doc:  # billing renders at its own dpi
        page = len(base64.standard_b64encode(doc[0].get_pixmap(dpi=billing_stage.RENDER_DPI).tobytes("png")))
    peak = _peak(lambda: billing_stage.run(sr))
    assert client.calls == -(-PAGES // billing_stage.PAGES_PER_CALL)
    rec = json.loads((sr.slug_dir / "billing_extract.jsonl").read_text().splitlines()[-1])
    assert rec["pages"] == PAGES and rec["failures"] == []
    # WORKERS calls of PAGES_PER_CALL pages each in flight, and a little slack.
    bound = billing_stage.WORKERS * billing_stage.PAGES_PER_CALL + 6
    assert bound < PAGES, "the document is not larger than what is in flight"
    assert peak < bound * page, f"held {peak / page:.1f} pages' pictures at once"


def test_billing_queued_holds_one_group(job_dir: Path, firm_config_path: Path, data_root: Path, monkeypatch) -> None:
    client = Scripted(lambda p: _msg(BILL))
    sr = _sr(job_dir, firm_config_path, data_root, client)
    _billing_docs(sr, {"Example pooled bill": _noise_scan(), "Example second bill": _noise_scan(4)})
    page = _one_page_b64(sr.slug_dir / "raw" / "Example pooled bill.pdf")
    monkeypatch.setattr(page_images, "GROUP_B64_BUDGET", 6 * page)
    sizes: list[int] = []

    def batch_call(stage, items, on_result, **kw):
        sizes.append(len(items))
        for it in items:
            on_result(it, NS(text=BILL, usage=NS(input_tokens=1, output_tokens=1)), None)
        return llm.BatchSummary(ok=[it.custom_id for it in items])

    monkeypatch.setattr(sr.doorway, "batch_stages", frozenset({"billing"}))
    monkeypatch.setattr(sr.doorway, "batch_call", batch_call)
    peak = _peak(lambda: billing_stage.run(sr))
    assert len(sizes) > 1 and client.calls == []
    recs = [json.loads(x) for x in (sr.slug_dir / "billing_extract.jsonl").read_text().splitlines()]
    assert [(r["file"], r["pages"], r["failures"]) for r in recs] == [
        ("Example pooled bill", PAGES, []),
        ("Example second bill", 4, []),
    ]
    assert all(len(r["chunks"]) == -(-r["pages"] // billing_stage.PAGES_PER_CALL) for r in recs)
    assert peak < 14 * page, f"held {peak / page:.1f} pages' pictures at once"


# ---- the pool itself --------------------------------------------------------------
def test_stream_pool_pulls_only_when_a_worker_is_free_and_stops_on_the_first_error(monkeypatch) -> None:
    """The pool holds at most ``workers`` pulled-and-unfinished items, and once
    a job has failed it pulls nothing more but the one pull already under way.

    Jobs after the failing one wait until the pool has seen the failure, so
    nothing completes, and no slot frees, while the failure is still on its way
    to the pool. Without that wait the count measured scheduling, not the pool:
    a loaded runner that put the failing thread to sleep let the other workers
    finish and pull more jobs, all of them pulled before the failure existed
    (merge queue, 2026-12-11: 25 pulled against a bound of 24)."""
    FAIL, WORKERS = 20, 3
    seen = threading.Event()

    class _Halt(threading.Event):
        """The pool's stop signal, which also tells the waiting jobs."""

        def set(self) -> None:
            super().set()
            seen.set()

    monkeypatch.setattr(
        page_images,
        "threading",
        NS(Event=_Halt, BoundedSemaphore=threading.BoundedSemaphore, Lock=threading.Lock),
    )
    pulled: list[int] = []
    peak = [0]
    lock = threading.Lock()
    done = [0]

    def source():
        for i in range(50):
            with lock:
                pulled.append(i)
                held = len(pulled) - done[0]
                peak[0] = max(peak[0], held)
            yield i

    def fn(i: int) -> None:
        if i > FAIL:
            assert seen.wait(10), "the pool never saw the failure"
        else:
            threading.Event().wait(0.002)
        with lock:
            done[0] += 1
        if i == FAIL:
            raise OSError("no space left on device")

    with pytest.raises(OSError):
        page_images.stream_pool(source(), fn, WORKERS)
    assert peak[0] <= WORKERS
    # Jobs 0..FAIL, then at most one job for each other slot: those jobs wait,
    # so their slots never free, and the failing job's slot frees only after
    # the stop signal is set (a pull racing the signal takes one of them).
    assert len(pulled) <= FAIL + WORKERS, f"pulled {len(pulled)} after a failure at job {FAIL}"


def test_demand_a_group_still_in_the_queue_stops_before_the_next_is_sent(tmp_path: Path, monkeypatch) -> None:
    """The first group's batch is still processing when the wait ends: the job
    stops resumably and sends nothing more, as it did when every page was one
    batch. Nothing about the waiting group is written as read."""
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    data, src = _demand_data(tmp_path)
    monkeypatch.setattr(page_images, "GROUP_B64_BUDGET", 5 * _one_page_b64(src))

    class Slow(_Queued):
        def batch_call(self, stage: str, items: list, landed, **kw: Any) -> Any:
            self.sizes.append(len(items))
            return NS(timed_out=[it.custom_id for it in items])

    doorway = Slow()
    with pytest.raises(transcribe.BatchPending, match="still in the batch queue"):
        transcribe.run(data, doorway, "model-x", lambda _m: None, 4)
    assert len(doorway.sizes) == 1
    assert not (data / "partial" / "d1.jsonl").exists() or not (data / "partial" / "d1.jsonl").read_text().strip()
