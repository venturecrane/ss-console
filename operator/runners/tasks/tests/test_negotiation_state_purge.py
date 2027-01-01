"""Gone means gone for the negotiation watch's state (``negotiation/state.py``): one matter's cursor,
handled offers, attempt counters and holds are purged, another matter's are kept, and ``probe`` exits 1
while anything still names the matter. Built from the state files themselves (the seat's own run that
once wrote them was removed 2026-12-14; the firm's workspace writes the same files)."""

from __future__ import annotations

import json

from tasks import arrivals
from tasks.negotiation import state as state_mod

M1 = "11111111-1111-4111-8111-111111111111"
M2 = "22222222-2222-4222-8222-222222222222"
FILES = [{"id": "f1", "modified": "1"}, {"id": "f2", "modified": "2"}]


def _seed(st):
    arrivals.commit("negotiation", M1, FILES, data=st)
    arrivals.commit("negotiation", M2, [{"id": "f9", "modified": "1"}], data=st)
    (st / state_mod.HANDLED).write_text(json.dumps({M1: {"f2": [{"kind": "offer"}]}, M2: {"f9": [{"kind": "offer"}]}}))
    (st / state_mod.ATTEMPTS).write_text(json.dumps({"f2": 1, "held:v2:f1": 1, "f9": 2}))
    (st / state_mod.HELD).write_text(
        json.dumps([{"matter_id": M1, "file_id": "f2"}, {"matter_id": M2, "file_id": "f9"}])
    )


def test_one_matter_is_purged_and_probed_and_another_kept(tmp_path):
    st = tmp_path / "state"
    st.mkdir()
    _seed(st)
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1
    got = state_mod.purge_matter(st, M1)
    assert got["cursor"] == 1 and got["handled"] == 1 and got["attempts"] == 2 and got["held"] == 1
    assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 0
    assert arrivals.cursor("negotiation", M2, data=st) == {"f9": "1"}
    assert M1 not in (st / state_mod.HANDLED).read_text() and M2 in (st / state_mod.HANDLED).read_text()
    assert json.loads((st / state_mod.ATTEMPTS).read_text()) == {"f9": 2}
    assert json.loads((st / state_mod.HELD).read_text()) == [{"matter_id": M2, "file_id": "f9"}]


def test_a_dry_run_counts_and_removes_nothing(tmp_path):
    st = tmp_path / "state"
    st.mkdir()
    _seed(st)
    before = sorted((p.name, p.read_bytes()) for p in st.rglob("*") if p.is_file())
    got = state_mod.purge_matter(st, M1, dry_run=True)
    assert got["cursor"] == 1 and got["handled"] == 1
    assert sorted((p.name, p.read_bytes()) for p in st.rglob("*") if p.is_file()) == before


def test_what_the_looks_keep_of_a_matter_goes_with_it_and_the_days_money_stays(tmp_path):
    """FALSIFIER: count a wait by its file alone, and an email never asked about is named for ever: no other file of
    the state says whose it is."""
    st = tmp_path / "state"
    _seed(st)
    (st / state_mod.ASKED_BACK).write_text(
        json.dumps(
            {
                M1: {"b1": {"yes": True, "heard": [{"tab": 1, "side": "theirs", "cents": 1500000, "kind": "offer"}]}},
                M2: ["b9"],
            }
        )
    )
    other = state_mod.wait_key(M2, "w9")
    (st / state_mod.ATTEMPTS).write_text(json.dumps({state_mod.wait_key(M1, "w1"): 3, other: 2, "look:f1": 1}))
    state_mod.add_look_spend(st, "2026-10-20", "t1", 900_000)
    probe = ["probe", "--matter", M1, "--state-dir", str(st)]
    assert state_mod.main(probe) == 1
    got = state_mod.purge_matter(st, M1)
    assert (got["asked_back"], got["attempts"]) == (1, 2) and state_mod.main(probe) == 0
    assert not any(M1 in p.read_text() for p in st.rglob("*.json"))
    assert state_mod.load(st / state_mod.ATTEMPTS, {}) == {other: 2}
    assert (state_mod.asked_back(st, M1), state_mod.asked_back(st, M2)) == (set(), {"b9"})
    assert state_mod.look_spent(st, "2026-10-20") == 900_000


def test_each_new_store_alone_keeps_the_probe_failing(tmp_path):
    for n, (name, kept) in enumerate(
        (
            (state_mod.ASKED_BACK, {M1: ["b1"]}),
            (state_mod.ASKED_BACK, {M1: {"b1": {"yes": True, "heard": []}}}),
            (state_mod.ATTEMPTS, {state_mod.wait_key(M1, "w1"): 1}),
        )
    ):
        st = tmp_path / str(n)
        state_mod.dump(st / name, kept)
        assert state_mod.main(["probe", "--matter", M1, "--state-dir", str(st)]) == 1


def test_a_runs_looks_are_counted_once_on_their_day_and_a_week_is_kept(tmp_path):
    for day in range(1, 10):
        state_mod.add_look_spend(tmp_path, f"2026-10-{day:02d}", "t1", 100)
    state_mod.add_look_spend(tmp_path, "2026-10-09", "t1", 100)  # the same confirm run again
    state_mod.add_look_spend(tmp_path, "2026-10-09", "t2", 250)
    assert state_mod.look_spent(tmp_path, "2026-10-09") == 350 and state_mod.look_spent(tmp_path, "2026-10-10") == 0
    assert sorted(state_mod.load(tmp_path / state_mod.LOOK_SPEND, {})) == [f"2026-10-{d:02d}" for d in range(3, 10)]


def test_a_spend_record_that_does_not_read_costs_nothing_and_stops_nothing(tmp_path):
    (tmp_path / state_mod.LOOK_SPEND).write_text("[1, 2")
    assert state_mod.look_spent(tmp_path, "2026-10-09") == 0
