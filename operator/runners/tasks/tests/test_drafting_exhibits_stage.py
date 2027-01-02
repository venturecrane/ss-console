"""The exhibit stage's paid readings, holds and reply block, PR 2 (plan
2026-12-01, Examples 2 to 6; the holds of "Holds never take the responses down").

``exhibit_stage.stage`` runs on the PR 1 kit's matter with a scripted doorway:
every model answer is a value from a closed list, and code decides what it
means. Every name and number is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

from pathlib import Path


import exhibits_build_kit as K
from tasks.drafting import exhibits as X


class Limits:
    """The task's limits: ``cap`` in USD, checked as ``limits.Limits`` checks it."""

    usd_per_scanned_page = 0.012

    def __init__(self, cap: float = 1000.0) -> None:
        self.cap, self.checked = cap, []

    def check_before_paid(self, *, projected_usd, spent_usd, stage, batch=False):
        from tasks.limits import LimitHold

        self.checked.append((round(projected_usd, 2), stage))
        if spent_usd + projected_usd > self.cap:
            raise LimitHold("per_job_cap_usd", f"over the cap before {stage}")


# ---- review 2026-12-02: a page of the client's own records is never left out on a guess ---------


def test_a_medication_record_shaped_like_an_index_is_a_record():
    """Finding 1: lines of times are not a word index. FALSIFIER: the old line
    rule called page 2 a vendor index and left it out with no reading."""
    assert X.P.kind_of(K.medication_record(), "") == "record"
    assert X.P.kind_of(K.word_index(1), "") == "vendor_index"  # a page that says it is an index still leaves


# ---- release review 2026-12-02: the stage never takes the responses down, never spends past its price ----


def test_the_shared_page_reader_reads_a_picture_named_pdf_as_it_did(tmp_path):
    """Re-read round 3: ``pdf.PageImages`` sits under every kind's page read
    (demand, chronology, drafting). On a picture saved as ``.pdf`` it must
    neither raise nor end the process: it asks the per-page questions, as
    before the class. Run in a child process, so a segmentation fault fails
    this test instead of ending the suite."""
    import subprocess
    import sys

    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "a photo")
    path = tmp_path / "records.pdf"
    path.write_bytes(doc[0].get_pixmap(dpi=40).tobytes("png"))
    code = (
        "import sys\n"
        "import pymupdf\n"
        "from document_deliverables.matter_file.papers import pdf\n"
        "from document_deliverables.matter_file.papers.readable import vision_page\n"
        "pages = pdf.record_layers(sys.argv[1])\n"
        "doc = pymupdf.open(sys.argv[1])\n"
        "images = pdf.PageImages(doc)\n"
        "print(len(pages), [vision_page(doc, images, p['page'], p['text']) for p in pages])\n"
    )
    out = subprocess.run(  # noqa: S603 - the test's own fixed code and a tmp path, run in a child to survive a crash
        [sys.executable, "-c", code, str(path)], capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1], timeout=120,
    )  # fmt: skip
    assert out.returncode == 0, (out.returncode, out.stderr[-400:])
    assert out.stdout.split()[0] == "1"


def test_a_picture_saved_with_a_pdf_name_is_read_as_the_picture_it_is(tmp_path):
    """2026-12-16: it held the whole set by name, though a picture is a page like any scan."""
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 50), "a photo")
        png = doc[0].get_pixmap(dpi=40).tobytes("png")
    files = [K.File("9", "Photo of the scene.pdf", "/Medical/Clinic", "medical_records", blob=png)]
    m = K.make(tmp_path, files)
    rows = X.read_pages(m.data, K.firm(), K.FACTS)
    assert [(r["page"], r["needs_read"], bool(r.get("unopenable"))) for r in rows] == [(1, True, False)]
    assert X.sources(m.data)["9"].parent.name == "exhibit-image"
