"""Draft quality, wave 1 (2026-11-04): a quotation's page cite names the page
its words are on (gate 2c, drafting/pincheck.py) and a wrong one on exactly one
other page is moved; the digest's block-range cites are measured; the
skeleton's court line comes from the court's caption; the notes state only
what the record check measured; a repaired quote keeps the cited source's own
punctuation. Every word is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from tasks.demand import summarize

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


# ---- the digest's cites, measured ---------------------------------------------------


def test_digest_block_range_cites_are_counted():
    dg = (
        "Pain began after the event (FILE: clinic note.pdf, p. 2).\n"
        "Encounter summary (FILE: clinic note.pdf, pp. 1-14).\n"
        "Two pages (FILE: clinic note.pdf, pp. 3-4).\n"
        "Testimony (Bravo Dep. 12:3-9).\n"
    )
    assert summarize.cite_widths(dg) == {"cites": 3, "wide_cites": 1, "wide_pages_over": 3}


# ---- the skeleton's court line, from the court's caption ------------------------------


# ---- the notes state only what the check measured -------------------------------------


# ---- a repaired quote keeps the cited source's own punctuation ------------------------
