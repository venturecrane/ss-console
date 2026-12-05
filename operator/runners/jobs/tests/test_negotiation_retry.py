"""A document the negotiation watch keeps NEW because one of its rows was held
is read again on the next runs (up to three). Each retry must plan and announce
only what was held, never the offers the first read already entered or
announced (JR1, the code review of 2026-12-04): the firm got the same "New
offer ... Not entered" email on every retry, and an offer first entered with
its date only went in a second time when a re-read confirmed its amount.

Its own file (not ``test_negotiation_proof``): the goldens job imports that
module's helpers against the merge-base tree, which has no ``state`` module.
Every name, number and date is invented."""

from __future__ import annotations

import json

import pytest

from jobs import arrivals
from jobs.negotiation import state as state_mod
from test_negotiation import FILES, M1, Layout, _offer
from test_negotiation_proof import CLEAN, LETTER, _run, _table

# ---- a held document's retry announces nothing twice (2026-12-04) -------------------------------
#: A letter with the firm's demand (held by the review, so the document stays
#: new for a retry) and the carrier's $15,000 offer (settled on the first read).
RETRY_TEXT = LETTER + " Our demand of $90,000 was made October 1, 2026."
RETRY_DEMAND = _offer(kind="demand", by="Ashton", amount=90000, date="2026-10-01", author_side="paying_side")
RETRY_HOLD = _table("| MUST-FIX | 4 | that figure was a 998 offer | row 1: 'CCP 998' |")


class Tab(Layout):
    """A tab that keeps what is written to it, so each run reads the last one's rows."""

    def add_negotiation_rows(self, mid, rows, plaintiff_index=None, details=""):
        out = super().add_negotiation_rows(mid, rows, plaintiff_index, details)
        have = {r["row"]: r for r in self.rows}
        for a in rows:
            have.setdefault(a["row"], {"row": a["row"]}).update(a)
        self.rows = [have[n] for n in sorted(have)]
        self.details = self.details or details
        return out


def _retries(tmp_path, monkeypatch, layout, reads, text=RETRY_TEXT):
    """One run per entry of ``reads`` (the events the reader returns that run),
    on one state and one tab. Returns each run's verdict."""
    out = []
    for attempt, events in enumerate(reads, start=1):
        run_dir = tmp_path / f"r{attempt}"
        run_dir.mkdir()
        r, _, _ = _run(run_dir, monkeypatch, events, text=text, answer=RETRY_HOLD, layout=layout)
        r.state = tmp_path / "state"
        if attempt == 1:
            arrivals.commit("negotiation", M1, FILES, data=r.state)
        out.append(r.run())
    return out


FIRM_KEPT = {
    "rows": [{"row": 0, "offer_amount": "9000", "offer_date": "2026-08-01", "note": "firm"}],
    "details": "Firm's own summary",
}
FULL = {
    "rows": [
        {
            "row": i,
            "demand_amount": str(1000 + i),
            "demand_date": f"2026-01-0{i % 9 + 1}",
            "offer_amount": str(500 + i),
            "offer_date": f"2026-02-0{i % 9 + 1}",
            "note": "Our demand",
        }
        for i in range(10)
    ],
    "details": "Entered 10/9/26 from the offer letters and emails saved in this file.",
}


@pytest.mark.parametrize("tab", [FIRM_KEPT, FULL], ids=["firm_kept_tab", "ten_rows_full"])
def test_an_offer_not_entered_is_announced_once_however_many_retries(tmp_path, monkeypatch, tab):
    """FALSIFIER (JR1, 2026-12-04): the demand's hold kept the letter new, and
    each of its three reads emailed the firm "New offer ... Not entered" again."""
    got = _retries(tmp_path, monkeypatch, Tab(**tab), [[RETRY_DEMAND, _offer()]] * 3)
    assert [len(v["notices"]) for v in got] == [1, 0, 0]
    assert got[0]["notices"][0]["status"] == "not_entered"
    # The hold itself still retries, and is kept for SMD on the last try.
    assert [v["held"][0]["retry"] for v in got] == [True, True, False]
    assert arrivals.cursor("negotiation", M1, data=tmp_path / "state") == {"f1": "1", "f2": "1"}
    assert json.loads((tmp_path / "state" / state_mod.HANDLED).read_text()) == {}


def test_an_entered_offer_is_not_entered_or_announced_again_on_a_retry(tmp_path, monkeypatch):
    layout = Tab()
    got = _retries(tmp_path, monkeypatch, layout, [[RETRY_DEMAND, _offer()]] * 3)
    assert [len(v["notices"]) for v in got] == [1, 0, 0] and got[0]["notices"][0]["status"] == "entered"
    assert len(layout.calls) == 1 and len(layout.rows) == 1


def test_a_date_only_offer_confirmed_on_a_retry_is_not_a_second_row(tmp_path, monkeypatch):
    """FALSIFIER (JR1): entered with its date only on the first read, the offer
    went in AGAIN on a new row, and was emailed "entered" again, when the next
    read confirmed its amount."""
    layout = Tab()
    reads = [[RETRY_DEMAND, _offer(amount_confirmed=False)], [RETRY_DEMAND, _offer(amount_confirmed=True)]]
    got = _retries(tmp_path, monkeypatch, layout, reads)
    assert [len(v["notices"]) for v in got] == [1, 0]
    assert "with the date only" in got[0]["notices"][0]["text"]
    assert len(layout.calls) == 1 and len(layout.rows) == 1 and "offer_amount" not in layout.rows[0]


def test_a_retry_that_reads_another_date_for_the_same_offer_is_not_announced(tmp_path, monkeypatch):
    """FALSIFIER (JR1): a re-read that moved the date made a "possible
    duplicate" of the row the first read entered, and emailed the firm again."""
    layout = Tab()
    reads = [[RETRY_DEMAND, _offer()], [RETRY_DEMAND, _offer(date="2026-10-08")]]
    got = _retries(tmp_path, monkeypatch, layout, reads, text=RETRY_TEXT + " Sent October 8, 2026.")
    assert [len(v["notices"]) for v in got] == [1, 0]
    assert len(layout.calls) == 1 and len(layout.rows) == 1


def test_a_retry_still_enters_and_announces_the_offer_that_was_held(tmp_path, monkeypatch):
    """The other half: the retry exists for the held row, which is planned again
    and, when it passes, entered and announced once."""
    held_offer = _offer(by="Second Carrier", amount=20000, date="2026-10-01")
    text = RETRY_TEXT + " Second Carrier offers $20,000."
    answers = iter([_table("| MUST-FIX | 2 | wrong amount | row 2: 'policy limit' |"), CLEAN])
    out = []
    for attempt in (1, 2):
        run_dir = tmp_path / f"h{attempt}"
        run_dir.mkdir()
        r, _, _ = _run(run_dir, monkeypatch, [_offer(), held_offer], text=text, answer=next(answers))
        r.state = tmp_path / "state"
        if attempt == 1:
            arrivals.commit("negotiation", M1, FILES, data=r.state)
        out.append(r.run())
    assert [len(v["notices"]) for v in out] == [1, 1]
    assert "$15,000" in out[0]["notices"][0]["text"]
    assert "$20,000" in out[1]["notices"][0]["text"] and out[1]["notices"][0]["status"] == "entered"
    assert arrivals.cursor("negotiation", M1, data=tmp_path / "state") == {"f1": "1", "f2": "1"}


def test_the_lanes_state_purges_and_probes_one_matter(tmp_path, monkeypatch):
    """Gone means gone: the lane's state names matter ids, file ids and amounts."""
    _retries(tmp_path, monkeypatch, Tab(**FIRM_KEPT), [[RETRY_DEMAND, _offer()]])
    st = tmp_path / "state"
    other = "22222222-2222-4222-8222-222222222222"
    arrivals.commit("negotiation", other, FILES, data=st)
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1
    got = state_mod.purge_matter(st, M1)
    assert got["cursor"] == 1 and got["handled"] == 1 and got["attempts"] == 1
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 0
    assert arrivals.cursor("negotiation", other, data=st) == {"f1": "1"}
    assert M1 not in (st / state_mod.HANDLED).read_text() and "f2" not in (st / "attempts.json").read_text()
