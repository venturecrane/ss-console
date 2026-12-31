"""Served-set reading on a sentence about numbered requests, and the synthetic served-form shapes.

1. A served Judicial Council form (DISC-001) whose text layer is the printed
   blank form: its set number, parties and checkmarks are drawn, not text, so
   the one text read returns no set number, count or parties. The form set is
   still found: its count from the $0 pixel read, its number from the file or
   the matter, its parties from the record (``served_formset.py``).
2. A request that names one kind of set in passing, beside image-only exhibit
   files SMD wrote in the discovery folder: the request does not narrow the job
   and SMD's own files are never counted as discovery scans.

Every name, number and date is invented. The read is injected; no model is called.
"""

from __future__ import annotations

import pytest
from tasks.drafting import served_papers


@pytest.fixture(autouse=True)
def _firm_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the lines a held set gives the firm: the switch on
    (``served_holds.TELL_FIRM``; off is ``test_drafting_hold_firm_switch.py``)."""
    from tasks.drafting import served_holds

    monkeypatch.setattr(served_holds, "TELL_FIRM", True)


#: What the text read of a blank form returns: nothing the form's drawn fill-ins hold.
#: A served text set beside the form: a lane job always has one the Operator drafts.


# ---- 2b. a form set OUR side propounded is not served on us -----------------------------------


#: A served demand for production beside the form: the second text set the Operator drafts.


# ---- 2. a kind named in passing; SMD's own image-only files ------------------------------------

#: The 2026-11-21 request's shape, invented: special interrogatories named in passing,
#: and a sentence about numbered requests in a response paper.


def test_a_kind_in_a_sentence_about_numbered_requests_is_not_an_ask():
    assert served_papers.draft_asks("Fix Requests 5 and 8 of the Response to Request for Production.") == ""
