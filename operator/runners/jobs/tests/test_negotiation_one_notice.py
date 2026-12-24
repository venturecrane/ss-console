"""One email per offer, ever, on a matter (2026-12-23): the negotiation watch emailed the firm twice about one
offer, four hours apart, after the offer had been declined and with nothing entered on the matter. Whether an
offer was already announced was kept per document (file id, message index, kept only while the document waited
for a retry). It is now kept per matter by the offer itself (``state.offer_key``, ``announced.json``).

Each test runs two or more jobs through the real plan, writer and broker ledger and counts every email the firm
got across them. Made-up matters, files, amounts and words only (``negotiation_ws_kit``).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from negotiation_ws_kit import M1, Seat, carrier_email, eml, read, three
from test_negotiation_workspace import _letter

from jobs import arrivals, negotiation_lane
from jobs.negotiation import state as state_mod
from jobs.workspace_write import DONE, PARTWAY

OFFER = "We are authorized to offer $15,000 to resolve all claims."
LATER = "Our client again offers $15,000 in full settlement of all claims."
STAFF = {"row": 0, "demand_amount": "90000", "demand_date": "2026-09-01", "note": "typed by staff"}


def _seat(tmp_path, monkeypatch, *, firm_kept: bool = True, rows=None) -> Seat:
    """A matter seen before (its cursor holds an intake file). ``firm_kept``: its tab holds a row and a
    summary the firm wrote, so the Operator enters nothing there and every offer is a "not entered" email."""
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.matter(rows=rows if rows is not None else [STAFF] if firm_kept else None)
    if firm_kept:
        seat.sb.tabs[M1][0]["details"] = "Staff summary"
    seat.sb.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)
    return seat


def _run(seat: Seat, capsys, reads: dict, failed=()) -> tuple[str, dict]:
    """One job end to end: submitted, taken, planned, read (``reads`` by file id), entered."""
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    code, out = seat.enter(job, seat.record(job, plan, reads, failed), capsys)
    assert code == DONE, out
    return job, plan


def _emails(seat: Seat, jobs: list[str]) -> list[str]:
    return [n["text"] for j in jobs for n in seat.notices(j)]


def _reply_quoting(day: int, body: str) -> bytes:
    """The firm's reply declining the carrier's offer, the carrier's email quoted under it."""
    when = datetime(2026, 10, day, 18, 0, tzinfo=timezone.utc)
    text = (
        "Thank you. Our client declines that offer.\n\n"
        "On Mon, Oct 5, 2026 at 10:00 AM Casey Adjuster <casey@carrier.example> wrote:\n"
        f"> {body}\n"
    )
    return eml("Pat Lawyer <pat@firmlaw.example>", "Casey Adjuster <casey@carrier.example>", when, text)


# ---- A: the same offer in a second document --------------------------------------------------


def test_the_same_offer_in_a_second_document_a_later_job_reads_is_not_a_second_email(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1])) == 1 and "not entered" in _emails(seat, [j1])[0].lower()
    seat.sb.add_file("f2", "Re Offer 10-05", _reply_quoting(6, OFFER), "2026-10-06T18:00:00Z")
    j2, plan = _run(seat, capsys, {"f2": three(read(1, OFFER, "offer", 15000))})
    assert plan["planned"] == ["f2"]
    assert len(_emails(seat, [j1, j2])) == 1


def test_a_new_offer_of_the_same_amount_weeks_later_is_still_announced(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.add_file("f2", "Offer 10-28", carrier_email(LATER, 28), "2026-10-28T17:00:00Z")
    j2, _ = _run(seat, capsys, {"f2": three(read(0, LATER, "offer", 15000))})
    assert len(_emails(seat, [j1, j2])) == 2


# ---- B: the same file re-saved ------------------------------------------------------------------


def test_a_resaved_file_with_the_same_bytes_is_not_read_again_and_emails_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.files[M1][1]["modified"] = "2026-10-09T09:00:00Z"  # someone opened and saved it again
    j2, plan = _run(seat, capsys, {})
    assert plan["planned"] == [] and plan["documents"] == []  # no model reads the unchanged bytes
    assert len(_emails(seat, [j1, j2])) == 1
    assert arrivals.cursor("negotiation", M1, data=seat.state)["f1"] == "2026-10-09T09:00:00Z"


def test_a_resaved_file_whose_bytes_changed_is_read_again_and_emails_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    j1, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.blobs["f1"] = carrier_email(OFFER + "\n\nCasey", 5)
    seat.sb.files[M1][1]["modified"] = "2026-10-09T09:00:00Z"
    j2, plan = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert plan["planned"] == ["f1"]
    assert len(_emails(seat, [j1, j2])) == 1


# ---- C: a retry's re-read that moves the per-document key -----------------------------------------


def test_a_retry_that_reads_the_offer_differently_is_not_a_second_email(tmp_path, monkeypatch, capsys):
    """Run 1: three reads settle the offer (a "not entered" email) and one read names a second figure code
    cannot settle, so the document stays new. Runs 2 and 3 read it again; on run 3 the reads no longer pass
    on the offer's sentence, so it is surfaced under another per-document key. One email in all."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    stray = read(0, "We may revisit at mediation.", "offer", 9000)
    first = [
        [read(0, OFFER, "offer", 15000), stray],
        [read(0, OFFER, "offer", 15000)],
        [read(0, OFFER, "offer", 15000)],
    ]
    misquoted = [[read(0, "We offer 15,000 dollars now.", "offer", 15000), stray]] * 2 + [[]]
    jobs = [_run(seat, capsys, {"f1": first})[0]]
    assert "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)  # kept for the retry
    jobs.append(_run(seat, capsys, {"f1": misquoted})[0])
    jobs.append(_run(seat, capsys, {"f1": misquoted})[0])
    assert "f1" in arrivals.cursor("negotiation", M1, data=seat.state)
    assert len(_emails(seat, jobs)) == 1


# ---- the matter is consulted ---------------------------------------------------------------------


def test_an_offer_already_on_the_tab_written_another_way_in_another_kind_of_document_is_not_emailed(
    tmp_path, monkeypatch, capsys
):
    """A variation the fix was not built from: the firm typed the offer on its own tab as "$15,000.00"; the
    carrier's letter arrives as a PDF (a letter, no mail head) and says "15k"."""
    row = {**STAFF, "offer_amount": "$15,000.00", "offer_date": "2026-10-05"}
    seat = _seat(tmp_path, monkeypatch, rows=[row])
    letter = _letter(
        ["Sample Mutual", "9 Carrier Way", "October 6, 2026", "Pat Lawyer", "100 Main Street", "Re: Doe",
         "Dear Pat Lawyer:", "As discussed, we can do 15k to settle this claim."]
    )  # fmt: skip
    seat.sb.add_file("p1", "Settlement offer letter", letter, "2026-10-06T17:00:00Z", ext=".docx")
    j1, plan = _run(seat, capsys, {"p1": three(read(0, "we can do 15k to settle this claim.", "offer", 15000))})
    assert plan["planned"] == ["p1"]
    assert _emails(seat, [j1]) == []


def test_a_matter_whose_tab_cannot_be_read_waits_with_nothing_read_or_sent(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    layouts = seat.sb.get_matter_layouts
    seat.sb.get_matter_layouts = lambda mid, section="": (_ for _ in ()).throw(OSError("vendor down"))
    j1, plan = _run(seat, capsys, {})
    assert plan["planned"] == [] and _emails(seat, [j1]) == []
    assert "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)
    seat.sb.get_matter_layouts = layouts
    j2, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    j3, plan = _run(seat, capsys, {})
    assert len(_emails(seat, [j1, j2, j3])) == 1


# ---- a row the tab did not take --------------------------------------------------------------------


def _refusing(seat: Seat, times: int) -> list[int]:
    calls = [0]
    real = seat.sb.add_negotiation_rows

    def add(mid, rows, plaintiff_index=None, details=""):
        calls[0] += 1
        if calls[0] <= times:
            return {"status": "refused", "reason": "vendor said no"}
        return real(mid, rows, plaintiff_index=plaintiff_index, details=details)

    seat.sb.add_negotiation_rows = add
    return calls


def test_a_row_the_tab_did_not_take_is_entered_next_run_and_emailed_once_then(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, firm_kept=False)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _refusing(seat, 1)
    j1, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    assert _emails(seat, [j1]) == [] and "f1" not in arrivals.cursor("negotiation", M1, data=seat.state)
    j2, _ = _run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})
    texts = _emails(seat, [j1, j2])
    assert len(texts) == 1 and "Entered in Negotiation Details, row 1." in texts[0]
    assert seat.sb.tabs[M1][0]["rows"][0]["offer_amount"] == "15000"


def test_a_row_the_tab_never_takes_is_held_for_smd_after_three_runs_and_the_firm_is_sent_nothing(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch, firm_kept=False)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _refusing(seat, 99)
    jobs = [_run(seat, capsys, {"f1": three(read(0, OFFER, "offer", 15000))})[0] for _ in range(3)]
    assert _emails(seat, jobs) == []
    held = state_mod.load(seat.state / "held.json", [])
    assert [(h["file_id"], h["reason"]) for h in held] == [("f1", "the Operator could not enter it after three tries")]
    assert [a["code"] for a in seat.client.alerts] == ["review_held"]
    assert "f1" in arrivals.cursor("negotiation", M1, data=seat.state)
    assert not any(k.startswith(state_mod.WRITE_KEY) for k in state_mod.load(seat.state / state_mod.ATTEMPTS, {}))


# ---- the record is written before the email goes ----------------------------------------------------


def test_a_confirm_cut_short_after_the_record_sends_its_email_and_no_later_job_sends_another(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    real = negotiation_lane.report
    cut = [0]

    def report(*a, **k):
        cut[0] += 1
        if cut[0] == 1:
            raise OSError("the broker socket closed")
        return real(*a, **k)

    monkeypatch.setattr(negotiation_lane, "report", report)
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    rec = seat.record(job, plan, {"f1": three(read(0, OFFER, "offer", 15000))})
    dry = seat.dry(job, rec, capsys)
    code, _ = seat.enter(job, rec, capsys, dry=dry)
    assert code == PARTWAY and seat.notices(job) == []
    assert state_mod.announced(seat.state, M1)["offers"]  # written before the send
    code, out = seat.enter(job, rec, capsys, dry=dry)
    assert code == DONE, out
    seat.sb.add_file("f2", "Re Offer 10-05", _reply_quoting(6, OFFER), "2026-10-06T18:00:00Z")
    j2, _ = _run(seat, capsys, {"f2": three(read(1, OFFER, "offer", 15000))})
    assert len(_emails(seat, [job, j2])) == 1


# ---- the first run under the record --------------------------------------------------------------------


def test_the_first_run_records_what_the_matter_already_holds_and_emails_only_what_is_new(tmp_path, monkeypatch, capsys):
    """No record yet (a seat that sent notices before this). A document the cursor already held comes back with
    a moved stamp and new bytes, holding an offer told before: recorded, not emailed. An offer on the firm's tab:
    recorded. A new document's new offer: emailed."""
    seat = _seat(tmp_path, monkeypatch, rows=[{**STAFF, "offer_amount": "20000", "offer_date": "2026-09-20"}])
    seat.sb.add_file("f1", "Offer 10-05", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    arrivals.commit("negotiation", M1, seat.sb.list_files(M1), data=seat.state)  # told by the older code
    seat.sb.blobs["f1"] = carrier_email(OFFER + "\n\nCasey", 5)
    seat.sb.files[M1][1]["modified"] = "2026-10-09T09:00:00Z"
    seat.sb.add_file("f3", "Offer 10-30", carrier_email("We now offer $31,000.", 30), "2026-10-30T17:00:00Z")
    reads = {"f1": three(read(0, OFFER, "offer", 15000)), "f3": three(read(0, "We now offer $31,000.", "offer", 31000))}
    j1, _ = _run(seat, capsys, reads)
    texts = _emails(seat, [j1])
    assert len(texts) == 1 and "$31,000" in texts[0]
    got = state_mod.announced(seat.state, M1)
    cents = sorted(o["cents"] for o in got["offers"])
    assert got["seeded"] and cents == [1_500_000, 2_000_000, 3_100_000, 9_000_000]
    seat.sb.add_file("f2", "Re Offer 10-05", _reply_quoting(6, OFFER), "2026-10-06T18:00:00Z")
    j2, _ = _run(seat, capsys, {"f2": three(read(1, OFFER, "offer", 15000))})
    assert len(_emails(seat, [j1, j2])) == 1


# ---- the offer key ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        (("offer", 15000, "2026-10-05"), ("counter_offer", "$15,000.00", "2026-10-06"), True),
        (("offer", "15k", "2026-10-05"), ("offer", 15000.0, None), True),
        (("offer", 15000, "2026-10-05"), ("offer", 15000, "2026-10-28"), False),
        (("offer", 15000, "2026-10-05"), ("offer", 15500, "2026-10-05"), False),
        (("offer", 15000, "2026-10-05"), ("998_offer_to_us", 15000, "2026-10-05"), False),
        (("acceptance", None, "2026-10-05"), ("acceptance", None, None), True),
    ],
)
def test_one_offer_is_one_key_whatever_the_document_writes(a, b, same):
    ka, kb = (state_mod.offer_key("theirs", *x) for x in (a, b))
    assert state_mod.same_offer(ka, kb) is same
    assert state_mod.same_offer(ka, state_mod.offer_key("ours", *a)) is False
