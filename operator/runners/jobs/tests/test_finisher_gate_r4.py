"""The round-4 replay fixes (2026-11-30): the request's own day is a source, a
quotation is matched by its words and its ellipsis pieces, a capitalised
heading word the document uses passes (round 5: looked up, no longer dropped), and a moved request number is shown in ``values``.

Each test names the mutation that makes it fail. Every value is invented.
"""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

import docx

from jobs.drafting.finisher import accept as gate
from jobs.drafting.finisher.finish import request_days


def _doc(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BASE = _doc(
    [
        "EXAMPLE RESPONSES TO REQUESTS FOR PRODUCTION",
        "REQUEST FOR PRODUCTION NO. 4:",
        "Responding party will produce the invoices.",
        "REQUEST FOR PRODUCTION NO. 9:",
        "Responding party has no such documents.",
        "NOTES",
    ]
)
SOURCE = {"letter.txt": "The carrier wrote that the claim was closed - without further review - on the stated day."}
REQ = "Please add a note about the change."


def _accept(row: dict[str, Any], **kw: Any) -> Any:
    return gate.accept(BASE, REQ, [row], kw.pop("sources", {}), coverage=False, **kw)


def test_the_request_day_is_a_source() -> None:
    """MUTATION: drop ``dates`` from ``facts.Corpus`` and the note's day is unsourced."""
    row = {"region": "block:6", "old": "NOTES", "new": "NOTES: revised per the request of November 24, 2026"}
    assert isinstance(_accept(row), gate.Refused)
    assert isinstance(_accept(row, dates=[dt.date(2026, 11, 24)]), gate.Accepted)


def test_another_day_is_still_refused() -> None:
    """MUTATION: accept any date when ``dates`` is given and a fabricated day passes."""
    row = {"region": "block:6", "old": "NOTES", "new": "NOTES: revised per the request of March 2, 2019"}
    got = _accept(row, dates=[dt.date(2026, 11, 24)])
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"]


def test_request_days_reads_the_job_ulid() -> None:
    """MUTATION: ignore the job id in ``request_days`` and the job's day is lost."""
    ms = int(dt.datetime(2026, 11, 24, 18, tzinfo=dt.timezone.utc).timestamp() * 1000)
    a = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    ulid = "".join(a[(ms >> (5 * (9 - k))) & 31] for k in range(10)) + "0" * 16
    days = request_days(ulid, now=dt.datetime(2026, 12, 3, tzinfo=dt.timezone.utc))
    assert dt.date(2026, 11, 24) in days and dt.date(2026, 12, 3) in days


def test_a_quote_differing_only_in_punctuation_is_found() -> None:
    """MUTATION: drop ``_quote_by_words`` and a dash-for-comma quote is unsourced."""
    new = 'Responding party has no such documents; the carrier said "the claim was closed, without further review."'
    row = {"region": "block:5", "old": "Responding party has no such documents.", "new": new}
    assert isinstance(_accept(row, sources=SOURCE), gate.Accepted)


def test_an_ellipsis_splice_of_source_pieces_is_found_but_an_invented_piece_is_not() -> None:
    """MUTATION: accept a splice when only one piece is in the source and the invented half passes."""
    old = "Responding party has no such documents."
    ok = old + ' The carrier said "the claim was closed ... without further review on the stated day."'
    bad = old + ' The carrier said "the claim was closed ... and every bill was paid in full."'
    assert isinstance(_accept({"region": "block:5", "old": old, "new": ok}, sources=SOURCE), gate.Accepted)
    got = _accept({"region": "block:5", "old": old, "new": bad}, sources=SOURCE)
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"]


def test_a_capitalised_heading_word_found_in_the_document_passes() -> None:
    """Round 5 replaced the round-4 drop of every capitals word: each is looked
    up case-insensitively, so heading words the document uses pass (a word
    found nowhere is refused: ``test_finisher_gate_r5``). MUTATION: compare
    capitals words case-sensitively and the heading is refused."""
    row = {"region": "block:6", "old": "NOTES", "new": "NOTES FOR THE INVOICES"}
    assert isinstance(_accept(row), gate.Accepted)


def test_a_moved_request_number_is_shown_in_values() -> None:
    """MUTATION: drop the request-number kind from ``facts._typed`` and the move is invisible."""
    row = {"region": "block:2", "old": "NO. 4", "new": "NO. 9"}
    got = _accept(row)
    assert isinstance(got, gate.Accepted), got
    moved = [v for v in got.report["values"] if v["kind"] == "request number"]
    assert moved and moved[0]["old"].endswith("4") and moved[0]["new"].endswith("9") and moved[0]["also"] == [4]
