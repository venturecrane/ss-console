"""The library keeper (stock_keeper.py) on an invented firm: the keeper's own seat scripts run here against a
fake Smokeball, write record and library writer (stock_world.py). Every name, id and word is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the tasks venv's")
pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the tasks venv's")

from document_deliverables.library.keeper import stock_keeper as K, stock_keeper_state as S, stock_plan as P
from document_deliverables.seat.calls import seat_stock
from document_deliverables.support.tests import stock_world as W


class Killed(BaseException):
    """The keeper killed mid-pass: nothing in the keeper catches it."""


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _keeper(world: W.World, seat: Any, dry: bool = False, **kw: Any) -> K.Keeper:
    return K.Keeper(seat, S.home(world.root / "wr", dry), dry=dry, log=lambda _m: None, **kw)


def _state(world: W.World) -> dict[str, Any]:
    return S.read_json(S.home(world.root / "wr") / "pass.json", {})


def _new_pass(world: W.World) -> None:
    """The last pass made old: the next run begins a new one."""
    path = S.home(world.root / "wr") / "pass.json"
    st = S.read_json(path, {})
    st.update(complete_at=1, started=0)
    S.write_json(path, st)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)  # five listing chunks for thirty matters
    return w


def test_a_full_run_stocks_exactly_the_planned_picks(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: without the keeper the library holds none of the attorneys' own finals. With it, the three newest
    finished briefs per signer and every memo of each responsible attorney are stocked; the drafts are not."""
    code = _keeper(world, W.seat(world, monkeypatch)).run()
    assert code == "ok", _state(world)
    assert set(world.submitted) == W.EXPECTED and len(world.submitted) == len(W.EXPECTED)
    assert {e["attorney"] for e in world.examples} == {a.casefold() for a in W.ATTORNEYS}
    assert world.refused == []  # every pick met the broker verb's own field rules
    sources = S.read_json(S.home(world.root / "wr") / "sources.json", {})
    assert {e["file_id"] for e in world.examples} <= set(sources) and all(sources.values())
    st = _state(world)
    assert st["complete_at"] > 0 and not st["started"] and st["counts"]["planned"] == len(W.EXPECTED)


def test_a_second_pass_stocks_nothing_more(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    before = len(world.submitted)
    assert _keeper(world, seat).run() == "ok"
    assert len(world.submitted) == before


def test_killed_mid_listing_resumes_without_listing_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    n = {"listing": 0}

    def kill(op: str) -> None:
        n[op] = n.get(op, 0) + 1
        if op == "listing" and n["listing"] == 3:
            raise Killed

    world.kill = kill
    with pytest.raises(Killed):
        _keeper(world, seat).run()
    world.kill = lambda op: None
    assert _keeper(world, seat).run() == "ok"
    assert sorted(world.listed) == sorted(m["id"] for m in world.matters)  # each matter listed once
    assert set(world.submitted) == W.EXPECTED


def test_killed_mid_submitting_resumes_and_never_submits_twice(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    n = {"submit": 0}

    def kill(op: str) -> None:
        if op == "submit":
            n["submit"] += 1
            if n["submit"] == 4:
                raise Killed  # the root writer has the fourth; the keeper died before it heard

    world.kill = kill
    with pytest.raises(Killed):
        _keeper(world, seat).run()
    world.kill = lambda op: None
    judged_before = world.calls.count("judge")
    assert _keeper(world, seat).run() == "ok"
    # every candidate's verdict was kept: the one judging call is the re-check of the three examples now held
    assert world.calls.count("judge") == judged_before + 1
    assert len(world.submitted) == len(set(world.submitted))  # the one in flight was not sent again
    assert set(world.submitted) == W.EXPECTED


def test_out_of_budget_is_running_and_the_next_run_finishes(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat, clock = W.seat(world, monkeypatch), Clock()
    real = seat.listing

    def slow(ids: list[str]) -> dict[str, Any]:
        clock.t += 500
        return real(ids)

    monkeypatch.setattr(seat, "listing", slow)
    assert _keeper(world, seat, clock=clock, budget_s=1200).run() == "running"
    assert not _state(world).get("complete_at") and _state(world)["started"]
    assert _keeper(world, seat, clock=clock, budget_s=10**6).run() == "ok"
    assert sorted(world.listed) == sorted(m["id"] for m in world.matters)


def test_a_fresh_pass_and_a_switch_off_make_no_seat_call(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = world.root / "repo"
    (repo / "operator" / "ops-machine").mkdir(parents=True)
    reg = repo / "operator" / "ops-machine" / "workspaces.json"
    monkeypatch.setenv("OPS_REPO", str(repo))

    def switch(on: bool | None) -> None:
        wr = {} if on is None else {"stock_keeper": on}
        reg.write_text(json.dumps({"workspaces": {"x": {"app": "ops-x", "seat_app": "hermes-x", "workrunner": wr}}}))

    seat = W.seat(world, monkeypatch)
    for off in (None, False):
        switch(off)
        assert K.keep(world.root / "wr", "hermes-x", False, 60, seat=seat) == "off"
    assert world.calls == []
    # The dry run is the reading taken before the switch: it runs with the switch off, submits nothing and
    # leaves the real state untouched.
    assert K.keep(world.root / "wr", "hermes-x", True, 10**6, seat=seat) != "off"
    assert world.calls and world.submitted == []
    assert not S.read_json(S.home(world.root / "wr") / "pass.json", {})
    world.calls.clear()
    switch(True)
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    world.calls.clear()
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"
    assert world.calls == []


def test_a_failed_listing_keeps_old_rows_and_the_pass_is_not_complete(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    world.fail_listing = {"M02"}
    assert _keeper(world, seat).run() == "running"
    st = _state(world)
    assert st["counts"]["unlisted"] == 1 and st["started"] and st["complete_at"] == 1
    kept = S.read_json(S.home(world.root / "wr") / "listing" / "M02.json", {})
    assert {r["id"] for r in kept["rows"]} >= {"B10", "B11"}


def test_an_unreadable_roster_stops_before_anything(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    for roster in (None, b"{not json", json.dumps({"schema_version": 1, "attorneys": []}).encode()):
        world.roster = roster
        assert _keeper(world, W.seat(world, monkeypatch)).run() == "roster_unreadable"
    assert "listing" not in world.calls and world.submitted == []
    assert S.health_lines(world.root / "wr", True)[0] == "STOCKRUN 0 roster_unreadable"


def test_a_seat_that_takes_no_examples_stops_after_one(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The refusal's words are the overlay's (test_stock_keeper_state pins the mark to them)."""
    reason = f"this seat does not accept examples yet ({K.EXAMPLES_OFF_MARK} is off); nothing written"
    world.answer = lambda side: {"status": "rejected", "reasons": [reason]}
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "examples_not_enforced"
    assert len(world.submitted) == 1
    assert S.read_json(S.home(world.root / "wr") / "submitted.json", {}) == {}  # tried again once switched on


def test_a_pending_submit_is_never_sent_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.answer = lambda side: {"status": "accepted_pending_install", "reasons": []}
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    first = list(world.submitted)
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok"
    assert world.submitted == first and set(first) == W.EXPECTED  # held its slot; nothing more planned


def test_a_retired_file_is_never_stocked_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.superseded = [{"file_id": "OLD-COPY", "sha256": W.sha(world.blobs["B03"]), "retired": True}]
    _keeper(world, W.seat(world, monkeypatch)).run()
    assert "B03" not in world.submitted and "B00" in world.submitted  # the next newest took its place


def _operator_files(world: W.World) -> None:
    """OP1: a brief the Operator created on M01 (its own bytes); CPY: a copy it uploaded on M05 of the firm's B12."""
    world.add("M01", "OP1", "Mediation Brief final.docx", W.brief(W.ATTORNEYS[0], "op"), "2026-08-01T00:00:00Z", "U-op")
    world.add("M05", "CPY", "Mediation Brief copy.docx", world.blobs["B12"], "2026-08-02T00:00:00Z", "U-op")
    op = W.sha(world.blobs["OP1"])
    world.record([
        ("r1", "2026-07-01T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M01/documents/files", "returned_id": "OP1", "status": 200}),
        ("r2", "2026-07-01T00:00:01Z", op, {"phase": "result", "method": "PUT", "path": "/matters/M01/documents/files/OP1/content", "status": 200}),
        ("r3", "2026-07-02T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M05/documents/files", "returned_id": "CPY", "status": 200}),
        ("r4", "2026-07-02T00:00:01Z", W.sha(world.blobs["B12"]), {"phase": "result", "method": "PUT", "path": "/matters/M05/documents/files/CPY/content", "status": 200}),
    ])  # fmt: skip


def test_an_operator_file_is_refused_and_when_held_is_stockbad(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the Operator's own brief is the newest on M01; stocked, our words become the attorney's voice."""
    _operator_files(world)
    key = W.ATTORNEYS[0].casefold()
    world.examples = [
        {"file_id": "OP1", "sha256": W.sha(world.blobs["OP1"]), "kind": "mediation_brief", "attorney": key,
         "set_type": None, "source_matter_id": "M01", "size": 10, "accepted_at": "x"},
        {"file_id": "CPY", "sha256": W.sha(world.blobs["B12"]), "kind": "mediation_brief", "attorney": "x",
         "set_type": None, "source_matter_id": "M05", "size": 10, "accepted_at": "x"},
    ]  # fmt: skip
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert "OP1" not in world.submitted and "CPY" not in world.submitted
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    tag = P.roster_tag(W.ATTORNEYS)
    assert verdicts[P.key("mediation_brief", {"id": "OP1", "versionId": "v-OP1"}, tag)]["code"] == "operator_paper"
    lines = S.health_lines(world.root / "wr", True)
    assert "STOCKBAD mediation_brief OP1 operator_created" in lines
    assert not any(" CPY " in ln for ln in lines)  # the firm's own bytes, copied: not the Operator's words


def test_dry_writes_nothing_real_and_submits_nothing(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    code = _keeper(world, W.seat(world, monkeypatch), dry=True).run()
    assert code == "ok" and world.submitted == []
    assert not S.home(world.root / "wr").exists()
    dry = S.read_json(S.home(world.root / "wr", dry=True) / "pass.json", {})
    assert dry["counts"]["planned"] == len(W.EXPECTED)


def test_purge_and_probe_a_matter(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    _keeper(world, W.seat(world, monkeypatch)).run()
    _keeper(world, W.seat(world, monkeypatch), dry=True).run()
    wr = world.root / "wr"
    assert S.probe(wr, "M02")
    assert K.main(["probe", str(wr), "--matter", "M02"]) == 1
    assert K.main(["purge", str(wr), "--matter", "M02"]) == 0
    assert S.probe(wr, "M02") == [] and S.probe(wr, "M01")


# -- the bug review's cases (2026-12-21) -------------------------------------------------------------------


def _write(rid: str, ts: str, method: str, path: str, returned: str = "", digest: str = "") -> tuple:
    return (
        rid,
        ts,
        digest,
        {"phase": "result", "method": method, "path": path, "returned_id": returned, "status": 200},
    )


def _verdict(world: W.World, kind: str, fid: str) -> dict[str, Any]:
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    return verdicts[P.key(kind, {"id": fid, "versionId": f"v-{fid}"}, P.roster_tag(W.ATTORNEYS))]


def test_an_own_upload_from_before_the_record_is_ours_and_leaves_the_owner_known(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a file the Operator uploaded before its record began counted as "outside" its owner, so the
    owner read as shared, and the old upload, with nothing else to say whose it was, was stocked as the firm's."""
    a = W.ATTORNEYS[0]
    world.add("M01", "NEW1", "Mediation Brief n.docx", W.brief(a, "n1"), "2026-07-01T00:00:00Z", "U-op")
    world.add("M01", "PRE1", "Mediation Brief p.docx", W.brief(a, "p1"), "2025-12-01T00:00:00Z", "U-op")
    world.record([_write("r1", "2026-07-01T00:00:00Z", "POST", "/matters/M01/documents/files", "NEW1")])
    assert P.owner(_rows(world), _record(world)) == ("U-op", "owner_known")
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert _verdict(world, "mediation_brief", "PRE1")["ours_code"] == "operator_owner"
    assert not {"NEW1", "PRE1"} & set(world.submitted) and set(world.submitted) == W.EXPECTED


def test_a_tasks_runner_delivery_is_ours_and_a_file_smd_added_by_hand_is_not(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the record read SMOKEBALL_WRITE rows alone; the task runner's filings are exempt from those
    and recorded on DELIVERY_PROVEN, so its newest brief, owned like the firm's files, was stocked as theirs."""
    a = W.ATTORNEYS[0]
    world.add("M01", "JR1", "Mediation Brief j.docx", W.brief(a, "j1"), "2026-08-01T00:00:00Z")
    world.add("M01", "ADD1", "Mediation Brief a.docx", W.brief(a, "a1"), "2026-08-02T00:00:00Z")
    world.record([("d1", "2026-08-01T00:05:00Z", "", {"work_kind": "drafting", "files": [{"file_id": "JR1",
                  "sha256": W.sha(world.blobs["JR1"]), "size": 9}]})], "DELIVERY_PROVEN")  # fmt: skip
    world.record([("x1", "2026-08-02T00:05:00Z", "", {"added_files": [{"file_id": "ADD1"}]})], "MEDCHRON_TASK_ADDED")
    # the delivery shares its owner with every firm file after the record began: the owner cannot tell
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "owner_shared"
    assert _verdict(world, "mediation_brief", "JR1")["ours_code"] == "operator_created"
    assert _verdict(world, "mediation_brief", "ADD1")["ours_code"] == "firm_by_record"
    assert "JR1" not in world.submitted and "ADD1" in world.submitted
    assert S.health_lines(world.root / "wr", True)[0].endswith(" owner_shared")


def _rows(world: W.World) -> list[dict[str, Any]]:
    return [{**r, "matter_id": m} for m, rows in world.files.items() for r in rows]


def _record(world: W.World) -> Any:
    got = seat_stock.StockSeat(W.Inner(world)).record("", "")
    return P.written(got["rows"], True, got["first_ts"])


def test_a_file_older_than_the_record_with_no_known_owner_is_never_stocked(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a file created before the record began read as firm_by_record when nothing could say whose it
    was. The record begins at the later of its writers' first rows (here the first delivery proof)."""
    world.record([("d0", "2026-02-15T00:00:00Z", "", {"work_kind": "drafting", "files": []})], "DELIVERY_PROVEN")
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    old = {f"B{a}{n}" for a in range(3) for n in (0, 1)}  # created 2026-01-10 and 2026-02-10
    assert all(_verdict(world, "mediation_brief", f)["ours_code"] == "before_record_owner_unknown" for f in old)
    assert not old & set(world.submitted) and {f"B{a}{n}" for a in range(3) for n in (2, 3)} <= set(world.submitted)
    assert _state(world)["counts"]["before_record_owner_unknown"] >= len(old)


@pytest.mark.parametrize("delivered", ["MEDCHRON_JOB_DELIVERED", "MEDCHRON_TASK_DELIVERED"])
def test_a_staff_resave_of_operator_bytes_is_ours_and_the_firms_earlier_file_is_not(
    world: W.World, monkeypatch: pytest.MonkeyPatch, delivered: str
) -> None:
    """FALSIFIER: a person's re-save of the Operator's draft under their own name was the firm's (its bytes then
    counted as a firm digest). Both orders: bytes the Operator wrote first are ours; bytes the firm had first are
    the firm's, and the Operator's later upload of them is a copy."""
    a, b = W.ATTORNEYS[:2]
    ours, theirs, chron = W.brief(a, "o1"), W.brief(b, "t1"), W.brief(a, "c1")
    world.add("M01", "OPW", "Mediation Brief w.docx", ours, "2026-07-01T00:00:00Z", "U-op")
    world.add("M01", "RS1", "Mediation Brief r.docx", ours, "2026-07-05T00:00:00Z", "U-staff")
    world.add("M02", "FF1", "Mediation Brief f.docx", theirs, "2026-06-01T00:00:00Z", "U-staff")
    world.add("M05", "CP2", "Mediation Brief c.docx", theirs, "2026-07-02T00:00:00Z", "U-op")
    world.add("M01", "RS2", "Mediation Brief s.docx", chron, "2026-08-05T00:00:00Z", "U-staff")
    world.record([
        _write("r1", "2026-07-01T00:00:00Z", "POST", "/matters/M01/documents/files", "OPW"),
        _write("r2", "2026-07-01T00:00:01Z", "PUT", "/matters/M01/documents/files/OPW/content", "OPW", W.sha(ours)),
        _write("r3", "2026-07-02T00:00:00Z", "POST", "/matters/M05/documents/files", "CP2"),
        _write("r4", "2026-07-02T00:00:01Z", "PUT", "/matters/M05/documents/files/CP2/content", "CP2", W.sha(theirs)),
    ])  # fmt: skip
    # a kind of work that keeps only the sha256 of what it filed (no file id): its bytes are the Operator's too, under
    # either name the Record has for a delivery
    world.record([("m1", "2026-08-01T00:00:00Z", "", {"files": [{"name": "x", "sha256": W.sha(chron)}]})],
                 delivered)  # fmt: skip
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert _verdict(world, "mediation_brief", "RS1")["ours_code"] == "operator_bytes"
    assert _verdict(world, "mediation_brief", "RS2")["ours_code"] == "operator_bytes"
    assert _verdict(world, "mediation_brief", "FF1")["ours"] is False
    assert {"RS1", "RS2", "OPW", "CP2"}.isdisjoint(world.submitted) and "FF1" in world.submitted


def test_the_document_library_matter_is_never_a_source_and_a_lost_folder_stocks_nothing(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a firm final in the Document Library's matter was stocked again as a new example; and a library
    folder that could not be found widened the "copy in the library" rule to the whole matter."""
    world.add("M30", "LIB1", "Mediation Brief l.docx", W.brief(W.ATTORNEYS[0], "l1"), "2026-09-01T00:00:00Z",
              folder="F-lib")  # fmt: skip
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert "LIB1" not in world.submitted and set(world.submitted) == W.EXPECTED
    (world.root / "second").mkdir()
    world2 = W.firm(world.root / "second")
    world2.folder = None
    assert _keeper(world2, W.seat(world2, monkeypatch)).run() == "library_unreadable"
    assert world2.submitted == [] and "judge" not in world2.calls


def test_a_failed_download_is_retried_and_kept_unreadable_after_three_runs(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: one failed download was cached as unreadable for good, and the pass called itself complete."""
    world.fail_download = {"B03"}
    seat = W.seat(world, monkeypatch)
    for _ in range(K.MAX_FAILS - 1):
        assert _keeper(world, seat).run() == "running"
        assert _state(world)["counts"]["failed"] == 1 and not _state(world).get("complete_at")
    world.fail_download = set()  # it downloads now: judged, never cached as unreadable
    assert _keeper(world, seat).run() == "ok" and "B03" in world.submitted
    _new_pass(world)
    world.add("M01", "B04", "Mediation Brief 04.docx", W.brief(W.ATTORNEYS[0], "b04"), "2026-05-10T00:00:00Z")
    world.fail_download = {"B04"}
    for n in range(K.MAX_FAILS):
        assert _keeper(world, seat).run() == ("ok" if n == K.MAX_FAILS - 1 else "running")
    assert _verdict(world, "mediation_brief", "B04")["code"] == "unreadable"


def _made(blob: bytes) -> str:
    from tasks.library_setup import stock

    made, _answer = stock.example_made("mediation_brief", blob, None, ours=False)
    assert made is not None
    return W.sha(made.data)


def test_the_library_holds_the_made_files_sha_and_a_copy_of_a_held_or_retired_one_is_never_stocked(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the ledger holds the sha256 of the example as made (saved fonts dropped), so a byte-identical
    copy under another file id read as new: a retired example came back, a held one took a second slot."""
    for fid in ("B03", "B13"):
        world.blobs[fid] = W.with_font(world.blobs[fid])
    retired, held = _made(world.blobs["B03"]), _made(world.blobs["B13"])
    assert retired != W.sha(world.blobs["B03"])
    world.superseded = [{"file_id": "GONE", "sha256": retired, "retired": True}]
    world.examples = [{"file_id": "KEPT", "sha256": held, "kind": "mediation_brief", "attorney": "someone else",
                       "set_type": None, "source_matter_id": "M02", "size": 10, "accepted_at": "x"}]  # fmt: skip
    world.add("M02", "KEPT", "Mediation Brief kept.docx", world.blobs["B13"], "2025-01-01T00:00:00Z")
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert "B03" not in world.submitted and "B13" not in world.submitted
    counts = _state(world)["counts"]
    assert counts.get("retired", 0) >= 1 and counts.get("in_library", 0) >= 1
    assert _verdict(world, "mediation_brief", "B13")["pick"]["made_sha"] == held


def test_a_roster_change_judges_every_file_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: verdicts were kept by file and version alone, so an attorney who joined never had a paper
    signed by them judged against the roster that names them."""
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    people = [{"name": n, "emails": [f"p{i}@firm.invalid"]} for i, n in enumerate([*W.ATTORNEYS, "Devon Quarrel"])]
    world.roster = json.dumps({"schema_version": 1, "attorneys": people}).encode()
    before = world.calls.count("judge")
    assert _keeper(world, seat).run() == "ok"
    assert world.calls.count("judge") > before + 1  # more than the held re-check: every candidate again
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert verdicts and all(k.endswith("|" + P.roster_tag([*W.ATTORNEYS, "Devon Quarrel"])) for k in verdicts)


def test_a_submit_the_ledger_never_shows_frees_its_slot_and_is_sent_at_most_twice(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a timeout the intake never completed held its slot forever, and nothing said how often a
    file could be sent."""
    world.answer = lambda side: {"status": "timeout", "reasons": []}
    seat = W.seat(world, monkeypatch)
    sent_each = []
    for _ in range(6):
        _keeper(world, seat).run()
        sent_each.append(len(world.submitted))
        _new_pass(world)
        world.examples = []  # the intake never finished any of them
    n = len(W.EXPECTED)
    assert sent_each[:4] == [n, n, 2 * n, 2 * n]  # held one further pass, then freed and sent again
    assert all(world.submitted.count(f) == P.MAX_TRIES for f in W.EXPECTED)  # then never: older papers get a turn
    assert max(world.submitted.count(f) for f in world.submitted) == P.MAX_TRIES


def test_a_waiting_submit_counts_its_bytes_against_the_kinds_cap() -> None:
    """FALSIFIER: a pick waiting to install took a slot but none of the byte budget."""
    waiting = {"F1": {"status": "timeout", "kind": "mediation_brief", "size": 3000, "sha256": "a" * 64}}
    assert P._slots({}, waiting)[3] == {"mediation_brief": 3000}


def test_a_held_library_example_with_no_listing_row_is_no_false_stockbad_and_one_with_no_matter_is_counted(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a held example in the Document Library's matter that the listing does not show was judged
    without its matter, so the Operator's upload of a firm final there read as the Operator's paper; and a held
    example the keeper could not check at all was skipped in silence."""
    world.blobs["LIBX"] = world.blobs["B12"]
    world.unlisted = {"LIBX"}
    world.record([_write("r1", "2026-07-01T00:00:00Z", "POST", "/matters/M30/documents/files", "LIBX")])
    world.examples = [
        {"file_id": "LIBX", "sha256": W.sha(world.blobs["LIBX"]), "kind": "mediation_brief", "attorney": "x",
         "set_type": None, "source_matter_id": "M30", "size": 10, "accepted_at": "x"},
        {"file_id": "FIRMX", "sha256": "f" * 64, "kind": "mediation_brief", "attorney": "y", "set_type": None,
         "source_matter_id": None, "size": 10, "accepted_at": "x"},
    ]  # fmt: skip
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    lines = S.health_lines(world.root / "wr", True)
    assert not any(ln.startswith("STOCKBAD") for ln in lines) and "STOCKUNCHECKED 1" in lines


# -- the second review's cases (2026-12-21) ------------------------------------------------------------


def test_a_held_example_the_listing_no_longer_shows_is_checked_by_the_matter_the_keeper_kept(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the ledger does not name an example's matter (an older seat refuses a ledger with the key), so
    an example whose file left the listing could not be re-checked at all."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    assert all("source_matter_id" not in e for e in world.examples)
    world.files["M02"] = [r for r in world.files["M02"] if r["id"] != "B12"]
    world.unlisted = {"B12"}
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok"
    assert "STOCKUNCHECKED 0" in S.health_lines(world.root / "wr", True)
    world.examples.append({"file_id": "NOWHERE", "sha256": "e" * 64, "kind": "mediation_brief", "attorney": "x",
                           "set_type": None, "size": 10, "accepted_at": "x"})  # fmt: skip
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok"
    assert "STOCKUNCHECKED 1" in S.health_lines(world.root / "wr", True)


def test_the_made_folder_stays_the_hermes_users_and_is_always_removed(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the made folder was opened to every user of the seat, and one a failed make left stayed."""
    import glob

    from tasks.library_setup import stock

    before = set(glob.glob("/tmp/smd-stock-*"))
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert world.modes and set(world.modes) == {0o700}
    assert world.sweeps and all("-user hermes" in s and f"-mmin +{seat_stock.SPOOL_STALE_MIN}" in s
                                for s in world.sweeps)  # fmt: skip

    def broken(*_a: Any, **_k: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(stock, "write", broken)
    _new_pass(world)
    world.examples = []
    S.write_json(S.home(world.root / "wr") / "submitted.json", {})
    S.write_json(S.home(world.root / "wr") / "tries.json", {})
    _keeper(world, W.seat(world, monkeypatch)).run()
    assert set(glob.glob("/tmp/smd-stock-*")) <= before


def test_a_refusal_of_the_requests_shape_is_a_defect_never_a_paper_refused_for_good(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the stand-in seat bypassed the broker's verb, which refused every attorney key with a space;
    and a shape refusal put the file on the permanent refused list, so it was never stocked once fixed."""
    from workspace_broker import library_stock_verbs as verb

    real = verb.attorney_ok
    monkeypatch.setattr(verb, "attorney_ok", lambda v: v is None or (real(v) and " " not in v))
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "submit_defect"
    # One defect does not stop the picks after it: every planned pick was tried, and none was taken.
    assert world.refused == ["bad_request"] * len(W.EXPECTED) and world.submitted == []
    assert S.read_json(S.home(world.root / "wr") / "submitted.json", {}) == {}
    assert S.health_lines(world.root / "wr", True)[0].endswith(" submit_defect")
    monkeypatch.setattr(verb, "attorney_ok", real)  # the defect fixed: the next daily pass stocks them
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok" and set(world.submitted) == W.EXPECTED


def test_a_defect_that_stays_sends_each_version_at_most_twice_then_holds_it_out(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a defect refunded its try, so the same broken request was sent again every daily pass."""
    from workspace_broker import library_stock_verbs as verb

    real = verb.attorney_ok
    monkeypatch.setattr(verb, "attorney_ok", lambda v: v is None or (real(v) and " " not in v))
    seat = W.seat(world, monkeypatch)
    sent = []
    for _ in range(12):
        _keeper(world, seat).run()
        sent.append(len(world.refused))
        _new_pass(world)
    n = len(W.EXPECTED)
    assert sent[:2] == [n, 2 * n] and sent[-1] == sent[-2]  # it stops sending: each version is held out
    defects = S.read_json(S.home(world.root / "wr") / "defects.json", {})
    assert sum(defects.values()) == sent[-1] and set(defects.values()) == {2}
    assert _state(world)["counts"]["defect_held"] == len(defects)


def test_a_matter_whose_listing_always_fails_is_given_up_for_the_pass_and_tried_again_next(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: one matter that never listed kept every pass incomplete, so the workspace woke every hour."""
    world.fail_listing = {"M07"}
    seat = W.seat(world, monkeypatch)
    for _ in range(K.MAX_FAILS - 1):
        assert _keeper(world, seat).run() == "running"
    assert _keeper(world, seat).run() == "ok"
    assert "STOCKUNLISTED 1" in S.health_lines(world.root / "wr", True)
    world.fail_listing = set()
    _new_pass(world)
    world.listed.clear()
    assert _keeper(world, seat).run() == "ok" and "M07" in world.listed
    assert "STOCKUNLISTED 0" in S.health_lines(world.root / "wr", True)


def test_an_unknown_run_answer_waits_like_a_timeout(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the seat's ``unknown_run`` read as a refusal, so the file was never stocked or never waited."""
    world.answer = lambda side: {"state": "unknown_run"}
    seat = W.seat(world, monkeypatch)
    sent = []
    for _ in range(3):
        _keeper(world, seat).run()
        sent.append(len(world.submitted))
        _new_pass(world)
    n = len(W.EXPECTED)
    assert sent == [n, n, 2 * n]


def test_a_paper_the_library_could_not_take_by_size_never_takes_a_slot(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a paper over the library's copy ceiling was planned, refused, and its slot left empty."""
    from tasks.library_stock_seat import MAX_COPY_BYTES

    big = world.blobs["B03"] + b""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(big)) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as out:
        for info in src.infolist():
            out.writestr(info, src.read(info.filename))
        out.writestr("word/media/image1.png", bytes(range(256)) * (MAX_COPY_BYTES // 256 + 10))
    world.blobs["B03"] = buf.getvalue()
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert "B03" not in world.submitted and "B00" in world.submitted
    assert _state(world)["counts"]["too_large"] == 1


# -- the third review's cases (2026-12-21) -------------------------------------------------------------

_OFF = f"refused: {K.EXAMPLES_OFF_MARK} is off"
#: Each Stop code, and the one seat answer that causes it on a first run.
_FAULTS = {
    "roster_unreadable": ("roster", {"ok": False, "error": "no_roster"}),
    "ledger_unreadable": ("ledger", {"ok": False, "error": "unusable"}),
    "seat_unreachable": ("matters", {"ok": False, "error": "timeout"}),
    "record_unreadable": ("record", {"ok": False, "error": "record_unreadable"}),
    "examples_not_enforced": ("submit", {"status": "rejected", "reasons": [_OFF]}),
}


@pytest.mark.parametrize("code", [*_FAULTS, "library_unreadable"])
def test_no_stop_leaves_state_that_stops_the_next_run_once_the_fault_is_gone(
    world: W.World, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    """FALSIFIER: an unreadable library was cached with the pass's matters, so every later run of that pass
    stopped library_unreadable again with no fresh read of the seat."""
    seat = W.seat(world, monkeypatch)
    folder = world.folder
    if code == "library_unreadable":
        world.folder = None
    else:
        name, answer = _FAULTS[code]
        monkeypatch.setattr(seat, name, lambda *_a, **_k: dict(answer))
    assert _keeper(world, seat).run() == code
    world.folder = folder
    monkeypatch.undo()
    seat = W.seat(world, monkeypatch)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    assert _keeper(world, seat).run() == "ok" and set(world.submitted) == W.EXPECTED


def test_a_record_that_exists_and_cannot_be_read_stops_the_run_and_one_absent_does_not(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a locked audit database read as "no record", so a whole pass was judged without it and those
    verdicts were kept for good."""
    import sqlite3

    lock = sqlite3.connect(world.db)
    lock.execute("PRAGMA locking_mode = EXCLUSIVE")
    lock.execute("BEGIN EXCLUSIVE")
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "record_unreadable"
    assert S.read_json(S.home(world.root / "wr") / "verdicts.json", {}) == {} and world.submitted == []
    lock.rollback()
    lock.close()
    world.db.unlink()  # no database at all: a seat with no record yet, which the keeper reads as none
    assert _keeper(world, seat).run() in ("ok", "no_record")
    kept = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert kept and all(k.endswith("n") for k in kept)


def test_a_record_that_appears_later_judges_every_file_again(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: verdicts judged with no record were reused once the record existed."""
    record = world.db.read_bytes()
    world.db.unlink()
    seat = W.seat(world, monkeypatch)
    _keeper(world, seat).run()
    _new_pass(world)
    world.db.write_bytes(record)
    assert _keeper(world, seat).run() == "ok"
    kept = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert kept and all(k.endswith("r") for k in kept)


def test_a_seat_with_no_record_yet_ends_no_record_when_a_file_was_left_to_the_owner(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: a new firm's pass said ok while every older file was judged with no record to tell ours apart."""
    world.db.unlink()
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "no_record"
    assert S.health_lines(world.root / "wr", True)[0].endswith(" no_record")


def test_an_unreadable_library_kept_by_an_older_keeper_is_read_again(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the pass's cached matters were reused with the unreadable library an older keeper kept."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    _new_pass(world)
    root = S.home(world.root / "wr")
    S.write_json(root / "pass.json", {**S.read_json(root / "pass.json", {}), "started": 1.0})
    doc = S.read_json(root / "matters.json", {})
    S.write_json(root / "matters.json", {**doc, "read_at": 2.0, "library": {"state": "unreadable"}})
    _keeper(world, seat).run()
    assert S.read_json(root / "matters.json", {})["library"].get("state") == "ok"


# -- a shared owner and the seat's start (2026-12-22) ------------------------------------------------------


def _shared_world(world: W.World) -> None:
    """The seat began (its first row of any kind) before the record (its first delivery proof); the Operator's
    one created file and a later file it did not create carry the same owner id: a firm member's login."""
    world.record([("s0", "2025-06-01T00:00:00Z", "", {"kind": "boot"})], "SEAT_STARTED")
    world.record([("d0", "2026-02-15T00:00:00Z", "", {"work_kind": "drafting", "files": []})], "DELIVERY_PROVEN")
    a = W.ATTORNEYS[0]
    world.add("M01", "OPC", "Mediation Brief op.docx", W.brief(a, "op"), "2026-03-01T00:00:00Z", "U-login")
    world.add("M02", "SHR", "Mediation Brief sh.docx", W.brief(a, "sh"), "2026-04-01T00:00:00Z", "U-login")
    world.add("M03", "PRE", "Mediation Brief pre.docx", W.brief(a, "pre"), "2025-01-01T00:00:00Z", "U-login")
    world.add("M03", "MID", "Mediation Brief mid.docx", W.brief(a, "mid"), "2025-12-01T00:00:00Z", "U-login")
    world.record([_write("w1", "2026-03-01T00:00:00Z", "POST", "/matters/M01/documents/files", "OPC")])


def test_a_shared_login_still_sorts_the_firms_older_papers_by_owner_and_seat_start(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (a live seat's dry run): the Operator uploads under a firm member's login, so the owner rule
    gave up and every paper from before the record was 'cannot tell': none of the firm's older papers stocked."""
    _shared_world(world)
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "owner_shared"
    code = {f: _verdict(world, "mediation_brief", f)["ours_code"] for f in ("B00", "B01", "PRE", "MID")}
    assert code == {"B00": "firm_by_owner", "B01": "firm_by_owner", "PRE": "firm_before_seat",
                    "MID": "before_record_owner_unknown"}  # fmt: skip
    counts = _state(world)["counts"]
    assert counts["kept_firm_by_owner"] >= 6 and counts["kept_firm_before_seat"] == 1
    assert "MID" not in world.submitted


def test_verdicts_judged_under_the_old_rule_are_settled_again_without_a_download(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the cache kept 'cannot tell' for files a new input decides, until each was downloaded again."""
    world.record([("d9", "2026-02-15T00:00:00Z", "", {"work_kind": "drafting", "files": []})], "DELIVERY_PROVEN")
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    old = {f"B{a}{n}" for a in range(3) for n in (0, 1)}
    assert all(_verdict(world, "mediation_brief", f)["ours_code"] == "before_record_owner_unknown" for f in old)
    _shared_world(world)
    _new_pass(world)
    got = []
    real = W.Client.download_file
    monkeypatch.setattr(W.Client, "download_file", lambda self, m, f: (got.append(f), real(self, m, f))[1])
    _keeper(world, seat).run()
    assert all(_verdict(world, "mediation_brief", f)["ours_code"] == "firm_by_owner" for f in old)
    counts = _state(world)["counts"]
    assert counts["resettled"] >= len(old) and counts["rejudged"] == 0
    judged = [f for f in got if f in old]
    assert len(judged) == len(old & set(world.submitted))  # downloaded only to be made into the example


# -- the first real pass's loop (2026-12-22) ---------------------------------------------------------------


def test_held_examples_whose_judging_always_fails_are_given_up_and_the_pass_completes(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (the first real pass): the held re-check's judge batch failed on the seat every run; it was
    counted unjudged and the pass returned running before stocking, forever, on the same five files."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    held = len(world.examples)
    _new_pass(world)
    real = seat.judge
    monkeypatch.setattr(
        seat,
        "judge",
        lambda items, *a: real(items, *a) if items[0].get("kind") else {"ok": False, "error": "no_payload"},
    )
    codes = [_keeper(world, seat).run() for _ in range(K.MAX_FAILS)]
    assert codes == ["running"] * (K.MAX_FAILS - 1) + ["ok"]
    assert _state(world)["counts"]["judge_error_no_payload"] >= 1
    assert _state(world)["counts"]["unjudgeable"] == held
    _new_pass(world)
    assert _keeper(world, seat).run() == "ok"  # given up at this version: the next pass does not wait on them
    assert _state(world)["counts"].get("failed") is None


def test_every_batch_of_wanted_files_is_judged_not_only_the_first(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: the batch loop overwrote its own list after the first batch, so every later batch was empty and
    its files were neither judged nor counted."""
    monkeypatch.setattr(seat_stock, "JUDGE_BATCH", 2)
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok" and set(world.submitted) == W.EXPECTED


def test_a_seat_whose_verdict_takes_fewer_inputs_still_judges(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the workspace's judge script passed a verdict input the seat's older tasks package did not
    take, so every batch crashed with no answer."""
    from tasks.firmbase import uploader

    real = uploader.verdict

    def older(fid, owner, written, own, marks=None, copy=False, firm=frozenset(), sha=None, created=None):  # type: ignore[no-untyped-def]
        return real(fid, owner, written, own, marks, copy, firm, sha, created)

    monkeypatch.setattr(uploader, "verdict", older)
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok" and set(world.submitted) == W.EXPECTED


def test_a_refused_submission_keeps_its_refusal_code(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: a refused paper was skipped for good with no record of why."""
    world.answer = lambda side: {"status": "refused", "reasons": ["kind_has_no_examples", "words"]}
    _keeper(world, W.seat(world, monkeypatch)).run()
    sub = S.read_json(S.home(world.root / "wr") / "submitted.json", {})
    assert sub and {e["code"] for e in sub.values()} == {"kind_has_no_examples"}
    assert _state(world)["counts"]["refused_kind_has_no_examples"] == len(sub)


def _firm_verdicts(world: W.World, n: int) -> None:
    """``n`` more files judged the firm's own, at matters no listing shows: a firm whose set of firm digests is
    past what one argument word can carry."""
    path = S.home(world.root / "wr") / "verdicts.json"
    got = S.read_json(path, {})
    tag = next(iter(got)).rsplit("|", 1)[1]  # the roster's tag: a verdict kept under another one goes
    for i in range(n):
        digest = f"{i:064x}"
        got[f"|zz{i}|v1|{tag}"] = {"code": "judged", "ours": False, "ours_code": "firm_by_record", "sha256": digest}
    S.write_json(path, got)


def test_a_firm_with_thousands_of_own_files_still_judges_its_held_examples(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER (the first real pass, judge_error_unknown): every judging call carried every firm digest in its
    one argument word; past ~1400 the word is past what Linux takes (E2BIG), so the held re-check after the firm
    refresh failed whole every run. A call now carries only the digests its batch's records hold."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    _firm_verdicts(world, 3000)
    _new_pass(world)
    sent: list[int] = []
    real = seat.judge
    monkeypatch.setattr(
        seat, "judge", lambda items, r, o, firm, *a: sent.append(len(firm)) or real(items, r, o, firm, *a)
    )
    assert _keeper(world, seat).run() == "ok"
    counts = _state(world)["counts"]
    assert sent and max(sent) < 100 and not any(k.startswith("judge_error") for k in counts) and "failed" not in counts


def test_one_held_example_that_fails_its_batch_is_given_up_at_once_and_the_rest_are_judged(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: one file whose request the call cannot take failed its whole batch every run, so every file in
    it cost MAX_FAILS - 1 wasted runs. Judged a file at a time, the rest are judged and that one is kept at once."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    _new_pass(world)
    bad: list[str] = []
    real = seat.judge

    def judge(items: list[dict[str, Any]], *a: Any) -> dict[str, Any]:
        held = [i["file_id"] for i in items if not i.get("kind")]
        bad.extend(held[:1] if held and not bad else [])
        if bad and bad[0] in {i["file_id"] for i in items}:
            raise ValueError("a request this call cannot take")
        return real(items, *a)

    monkeypatch.setattr(seat, "judge", judge)
    assert _keeper(world, seat).run() == "ok"
    counts = _state(world)["counts"]
    assert counts["unjudgeable"] == 1 and counts["judge_error_value_error"] >= 1 and "failed" not in counts
    fails = S.read_json(S.home(world.root / "wr") / "fails.json", {})
    assert [n for t, n in fails.items() if t.startswith(bad[0] + "|")] == [K.MAX_FAILS]


def test_a_call_that_fails_for_every_file_alone_is_not_blamed_on_the_files(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A call broken for every file (not one file's request) gives no file up early: each counts a failed run."""
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat).run() == "ok"
    _new_pass(world)
    real = seat.judge

    def judge(items: list[dict[str, Any]], *a: Any) -> dict[str, Any]:
        if not items[0].get("kind"):
            raise ValueError("broken for every file")
        return real(items, *a)

    monkeypatch.setattr(seat, "judge", judge)
    codes = [_keeper(world, seat).run() for _ in range(K.MAX_FAILS)]
    assert codes == ["running"] * (K.MAX_FAILS - 1) + ["ok"]
    assert _state(world)["counts"]["unjudgeable"] == len(world.examples)


def test_a_failed_call_is_kept_as_a_code_and_a_dropped_link_is_transient() -> None:
    """FALSIFIER: an exception's type name ("OSError") is no code, so every failed call read ``unknown``."""
    import errno
    import subprocess

    from document_deliverables.seat.wire.seat_bound import SeatDraining

    def boom(exc: BaseException) -> Any:
        def fn() -> Any:
            raise exc

        return fn

    k = K.Keeper(None, Path("/nonexistent"))
    assert k._call(boom(OSError(errno.E2BIG, "x"))) == {"ok": False, "error": "o_s_error_e2big", "transient": False}
    assert k._call(boom(SeatDraining("x")))["transient"] is True
    assert k._call(boom(subprocess.TimeoutExpired("x", 1))) == {
        "ok": False, "error": "timeout_expired", "transient": True}  # fmt: skip
    assert k._call(lambda: {"ok": False, "error": "no_payload"})["transient"] is True


def test_a_call_past_what_one_argument_takes_is_refused_by_name_before_it_runs(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat = W.seat(world, monkeypatch)
    firm = [f"{i:064x}" for i in range(3000)]
    assert seat.judge([], [], None, firm) == {"ok": False, "error": "payload_too_large"}
    assert "judge" not in world.calls
