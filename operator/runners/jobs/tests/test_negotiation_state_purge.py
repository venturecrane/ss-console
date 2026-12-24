"""Gone means gone for the negotiation watch's state (``negotiation/state.py``): one matter's cursor,
announced offers, attempt counters (entry retries too) and holds, and the closed route's legacy files are purged, another matter's are kept, and ``probe`` exits 1
while anything still names the matter. Built from the state files themselves (the seat's own run that
once wrote them was removed 2026-12-14; the firm's workspace writes the same files)."""

from __future__ import annotations

import json

from jobs import arrivals
from jobs.negotiation import state as state_mod, told as told_mod

M1 = "11111111-1111-4111-8111-111111111111"
M2 = "22222222-2222-4222-8222-222222222222"
FILES = [{"id": "f1", "modified": "1"}, {"id": "f2", "modified": "2"}]


def _seed(st):
    arrivals.commit("negotiation", M1, FILES, data=st)
    arrivals.commit("negotiation", M2, [{"id": "f9", "modified": "1"}], data=st)
    (st / state_mod.LEGACY[0]).write_text(
        json.dumps({M1: {"f2": [{"kind": "offer"}]}, M2: {"f9": [{"kind": "offer"}]}})
    )
    offer = told_mod.offer_key("theirs", "offer", 15000, "2026-10-05")
    told_mod.record(st, M1, [offer], ["a" * 64], "J1")
    told_mod.record(st, M2, [offer], ["b" * 64], "J2")
    (st / state_mod.ATTEMPTS).write_text(
        json.dumps({"f2": 1, f"{state_mod.HELD_KEY}f1": 1, f"{state_mod.WRITE_KEY}f2": 1, "f9": 2})
    )
    (st / state_mod.HELD).write_text(
        json.dumps([{"matter_id": M1, "file_id": "f2"}, {"matter_id": M2, "file_id": "f9"}])
    )


def test_one_matter_is_purged_and_probed_and_another_kept(tmp_path):
    st = tmp_path / "state"
    st.mkdir()
    _seed(st)
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1
    got = state_mod.purge_matter(st, M1)
    assert got["cursor"] == 1 and got["legacy"] == 1 and got["announced"] == 1
    assert got["attempts"] == 3 and got["held"] == 1
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 0
    assert arrivals.cursor("negotiation", M2, data=st) == {"f9": "1"}
    assert M1 not in (st / state_mod.LEGACY[0]).read_text() and M2 in (st / state_mod.LEGACY[0]).read_text()
    assert not state_mod.record_path(st, M1).exists() and state_mod.record_path(st, M2).exists()
    assert not list((st / state_mod.ANNOUNCED).glob(f".{state_mod.record_path(st, M1).name}*"))
    assert json.loads((st / state_mod.ATTEMPTS).read_text()) == {"f9": 2}
    assert json.loads((st / state_mod.HELD).read_text()) == [{"matter_id": M2, "file_id": "f9"}]


def test_a_dry_run_counts_and_removes_nothing(tmp_path):
    st = tmp_path / "state"
    st.mkdir()
    _seed(st)
    before = sorted((p.name, p.read_bytes()) for p in st.rglob("*") if p.is_file())
    got = state_mod.purge_matter(st, M1, dry_run=True)
    assert got["cursor"] == 1 and got["legacy"] == 1 and got["announced"] == 1
    assert sorted((p.name, p.read_bytes()) for p in st.rglob("*") if p.is_file()) == before
