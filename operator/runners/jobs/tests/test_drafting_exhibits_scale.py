"""The exhibit build's time grows in step with the matter's pages, never faster.

WHY (2026-12-02): on a 6,102-page matter the page stage ran 6.5 minutes, a
second run 17, and the price step, which reads every page twice more, ran past
23 minutes with nothing logged and was stopped; matters of 467 to 1,678 pages
took 2 to 8 minutes. Two causes: the blank-page ink test copied each scanned
page's whole picture once per pixel row (about 1,650 copies a page at 150 dpi),
and every read of the matter re-opened and re-rendered every file. This file
pins the scaling on a synthetic matter (every word invented, made in the test)
at 300 and 3,000 pages: ten times the pages in at most about fifteen times the
time, the second read of the same matter opening no file, and the ink test
taking each picture's bytes once.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

import exhibits_build_kit as K
from jobs.drafting import exhibit_stage as S, exhibits as X

#: The page shapes a synthetic chart repeats: the client's typed records (the
#: anchors), continuation pages naming the client (the neighbour rule's), pages
#: code ties to no one, another person's page, a scan, a blank scan's back and
#: a cover. Short pages, small scans: the test measures growth, not one page.
_SCAN_SIZE = (150, 200)


def _pool() -> list[bytes]:
    import pymupdf

    texts = [
        f"VALLEY CLINIC VISIT\nPatient: {K.CLIENT}   DOB: {K.CLIENT_DOB}   MRN: {K.CLIENT_MRN}\nNeck pain improving.\n",
        f"NURSING NOTE CONTINUED\nPatient: {K.CLIENT}\nWalked in the hall.\n",
        "STATEMENT OF CHARGES\nAccount No. 77-1203\nOffice visit $150.00\n",
        f"DESERT HOSPITAL\nPatient: {K.OTHER}   DOB: {K.OTHER_DOB}   MRN: {K.OTHER_MRN}\nResting.\n",
        K.fax_cover(),
    ]
    out = []
    for t in texts:
        doc = pymupdf.open()
        doc.new_page(width=300, height=400).insert_text((20, 30), t, fontsize=7)
        out.append(doc.tobytes())
        doc.close()
    for ink in (True, False):  # a scanned page, and a blank scan's back
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 80), False)
        pix.set_rect(pix.irect, (255,))
        if ink:
            pix.set_rect(pymupdf.IRect(10, 10, 50, 30), (0,))
        doc = pymupdf.open()
        doc.new_page(width=_SCAN_SIZE[0], height=_SCAN_SIZE[1]).insert_image(
            pymupdf.Rect(0, 0, *_SCAN_SIZE), pixmap=pix
        )
        out.append(doc.tobytes())
        doc.close()
    return out


#: Each file's page order, by pool index: mostly the client's, with the rest
#: spread through it, so every rule runs on every size.
_ORDER = [0, 1, 0, 2, 1, 0, 5, 0, 1, 6, 0, 3, 0, 1, 0, 4]
#: The first file shows no one else, so the neighbour rule runs over all of it.
_CLIENT_ONLY = [0, 1, 1, 0, 2, 1, 0, 5, 1, 1, 0, 6, 1, 0, 4]


def _matter(tmp: Path, pages: int, files: int = 3) -> K.Matter:
    """``files`` charts of ``pages / files`` pages each: a file grows with the
    matter, so a cost that grows with a file's square shows."""
    import pymupdf

    pool = [pymupdf.open(stream=b, filetype="pdf") for b in _pool()]
    made = []
    per = pages // files
    for f in range(files):
        doc = pymupdf.open()
        for i in range(per):
            order = _CLIENT_ONLY if f == 0 else _ORDER
            doc.insert_pdf(pool[order[(i + f) % len(order)]])
        doc.set_metadata({"title": f"chart {f}"})
        made.append(K.File(str(f + 1), f"chart {f}.pdf", "/Medical/X", "medical_records", blob=doc.tobytes()))
        doc.close()
    for d in pool:
        d.close()
    return K.make(tmp, made)


def _whole(m: K.Matter) -> tuple[float, list[dict[str, Any]]]:
    """The $0 path a job runs, timed: the code read, the price's counts, the
    decision, and the summary and the reply's words."""
    X._LAYERS.clear()
    X._LAYERS_PAGES[0] = 0
    t = time.process_time()
    rows = X.read_pages(m.data, K.firm(), K.FACTS)
    S.counts(rows)
    S._whose(rows, {(r["id"], int(r["page"])): "none" for r in rows if not r.get("needs_read") and S._unsure(r)})
    rows = X.decide(m.data, rows, K.firm())
    S.delivery(m.data, rows, [])
    X.summary(m.data, rows, [])
    return time.process_time() - t, rows


@pytest.fixture(scope="module")
def matters(tmp_path_factory: pytest.TempPathFactory) -> tuple[K.Matter, K.Matter]:
    """The 300- and 3,000-page matters, made once for the file."""
    tmp = tmp_path_factory.mktemp("scale")
    return _matter(tmp / "s", 300), _matter(tmp / "l", 3000)


def test_ten_times_the_pages_take_at_most_about_fifteen_times_the_time(matters):
    small_m, large_m = matters
    _whole(small_m)  # warm the imports and the regular expressions
    small = min(_whole(small_m)[0] for _ in range(2))
    large, rows = _whole(large_m)
    assert len(rows) == 3000
    assert {r["decision"] for r in rows} >= {"keep", "keep_named", "leave_out", "leave_out_named"}
    assert large < 15 * small, (round(small, 2), round(large, 2))


def _signals(
    m: K.Matter, rows: list[dict[str, Any]]
) -> tuple[dict[int, dict[str, Any]], dict[int, str], dict[int, str | None]]:
    """Each typed page's signals and each page's print, as ``read_pages``
    computes them, so the passes after the read can be timed alone."""
    from jobs.drafting import exhibit_pages_rules as P
    from jobs.matter import pdf

    who = P.client(K.FACTS)
    texts = {fid: pdf.page_texts(p) for fid, p in m.paths.items()}
    prints = {fid: pdf.page_prints(p) for fid, p in m.paths.items()}
    docs = {fid: P.surnames_named("\n".join(t), who) for fid, t in texts.items()}
    from jobs.matter.page_sig import text_sig

    sig, at, words = {}, {}, {}
    for i, r in enumerate(rows):
        t = texts[r["id"]][int(r["page"]) - 1]
        at[i] = prints[r["id"]][int(r["page"]) - 1]
        words[i] = text_sig(t)
        if t.strip():
            sig[i] = {**P.signals(t, docs[r["id"]], who), "pic": False}
    return sig, at, words


def _passes(m: K.Matter) -> float:
    """The decision passes over the whole matter's rows, no file opened:
    whose page, second copies, the price's counts, the decision, the hold's
    share, the reply's words and the summary. Their own cost per page is
    microseconds, so a pass that compares pages pairwise shows here when the
    file reads would hide it."""
    from jobs.drafting import exhibit_pages_rules as P

    rows = X.read_pages(m.data, K.firm(), K.FACTS)
    sig, prints, words = _signals(m, rows)
    best = float("inf")
    for _ in range(3):
        fresh = [{**r, "whose": "unconfirmed"} for r in rows]
        t = time.process_time()
        P.whose(fresh, sig)
        P.duplicates(fresh, prints, words)
        S.counts(fresh)
        done = [{**r, "decision": X.decision_of(r)} for r in fresh]
        S._lost(done)
        S.delivery(m.data, done, [])
        X.summary(m.data, done, [])
        best = min(best, time.process_time() - t)
    return best


def test_the_decision_passes_grow_in_step_with_the_pages(matters):
    small_m, large_m = matters
    _passes(small_m)
    small, large = _passes(small_m), _passes(large_m)
    assert large < 15 * small, (round(small, 4), round(large, 4))


def test_a_second_read_of_the_same_matter_opens_no_file_and_reads_the_same(tmp_path, monkeypatch):
    """The price reads the matter twice and the stage twice: each later read
    takes the files' code reads from the first, as copies (a picture read's
    text written into one row never reaches the next read)."""
    m = _matter(tmp_path, 120)
    X._LAYERS.clear()
    X._LAYERS_PAGES[0] = 0
    first = X.read_pages(m.data, K.firm(), K.FACTS)
    opened: list[Path] = []
    real = X._layers
    monkeypatch.setattr(X, "_layers", lambda p: opened.append(p) or real(p))
    need = [(r["id"], int(r["page"])) for r in first if r.get("needs_read")]
    assert need
    again = X.read_pages(m.data, K.firm(), K.FACTS)
    read = X.read_pages(m.data, K.firm(), K.FACTS, {k: K.record(9) for k in need})
    assert opened == [] and again == first
    assert all(r.get("read") for r in read if (r["id"], int(r["page"])) in set(need))
    assert X.read_pages(m.data, K.firm(), K.FACTS) == first


def test_a_changed_file_is_read_again(tmp_path):
    m = _matter(tmp_path, 30)
    X.read_pages(m.data, K.firm(), K.FACTS)
    p = m.paths["1"]
    p.write_bytes(K.pdf([K.record(1)]))
    rows = [r for r in X.read_pages(m.data, K.firm(), K.FACTS) if r["id"] == "1"]
    assert len(rows) == 1


def test_the_ink_test_takes_each_pictures_bytes_once(tmp_path, monkeypatch):
    """WHY: ``Pixmap.samples`` copies the whole picture each time it is asked;
    asked once a pixel row it was about a second a full-size scanned page."""
    import pymupdf

    asked: list[str] = []
    for name in ("samples", "samples_mv"):
        prop = getattr(pymupdf.Pixmap, name)
        monkeypatch.setattr(
            pymupdf.Pixmap, name, property(lambda self, _n=name, _p=prop: asked.append(_n) or _p.fget(self))
        )
    p = tmp_path / "scans.pdf"
    p.write_bytes(K.pdf([K.SCANNED, K.PEN_SCAN, K.SCANNED]))
    got = X._ink(p, [1, 2, 3])
    assert len(asked) == 3, asked
    assert got[0] > X.BLANK_INK and got[1] > 0
