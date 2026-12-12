"""The negotiation watch's state on the volume: one matter purged and probed ("gone means gone").

The state names matter ids, file ids and offer amounts (``jobs/negotiation/state.py``), and the firm's
workspace route still writes it through the seat (cursor, handled offers, attempts, holds). Written here
directly, as the route leaves it; the old seat run that once wrote it in this test is removed.
Every id and figure is invented."""

from __future__ import annotations

import json

from jobs import arrivals
from jobs.negotiation import offer_check, state as state_mod

M1 = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
FILES = [{"id": "f1", "name": "Intake", "ext": ".pdf", "modified": "1"}]
NEW = FILES + [{"id": "f2", "name": "Offer letter 10-07", "ext": ".pdf", "modified": "1"}]


def _state(tmp_path):
    st = tmp_path / "state"
    arrivals.commit("negotiation", M1, NEW, data=st)
    arrivals.commit("negotiation", OTHER, FILES, data=st)
    offer = {"kind": "offer", "side": "theirs", "amount": "15,000.00", "date": "2026-10-07"}
    (st / state_mod.HANDLED).write_text(json.dumps({M1: {"f2": [offer]}, OTHER: {}}))
    (st / state_mod.ATTEMPTS).write_text(json.dumps({"f2": 1, f"{state_mod.HELD_KEY}f2": 1, "f9": 2}))
    offer_check.remember(st, [{"matter_id": M1, "file_id": "f2", "amount": "90,000.00", "date": "2026-10-01"}])
    return st


def test_the_lanes_state_purges_and_probes_one_matter(tmp_path):
    st = _state(tmp_path)
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1
    got = state_mod.purge_matter(st, M1)
    assert got["cursor"] == 1 and got["handled"] == 1 and got["attempts"] == 2 and got["held"] == 1
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 0
    assert arrivals.cursor("negotiation", OTHER, data=st) == {"f1": "1"}
    assert M1 not in (st / state_mod.HANDLED).read_text()
    assert json.loads((st / state_mod.ATTEMPTS).read_text()) == {"f9": 2}


def test_a_dry_run_counts_and_removes_nothing(tmp_path):
    st = _state(tmp_path)
    before = {p.name: p.read_text() for p in st.glob("*.json")}
    got = state_mod.purge_matter(st, M1, dry_run=True)
    assert got["cursor"] == 1 and got["handled"] == 1
    assert {p.name: p.read_text() for p in st.glob("*.json")} == before
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1
