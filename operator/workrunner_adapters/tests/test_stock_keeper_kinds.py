"""The library keeper stocks every slot a request can be laid, pleadings included (2026-12-22): a complaint the
firm filed is planned for its attorney's ``complaint`` slot, the other side's is skipped, and a kind whose rule
is new is stocked by the next tick. The keeper's own seat scripts run on an invented firm (stock_world.py);
every name, id and word here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the jobs venv's")
pytest.importorskip("jobs.firmbase.own_papers", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import seat_stock, stock_keeper as K, stock_keeper_state as S, stock_plan as P
from workrunner_adapters.seat_stock_scripts import SEAT_BEHIND
from workrunner_adapters.tests import stock_world as W

AVERY, BLAIR, CASEY = W.ATTORNEYS
OFF = "Morgan Vale"  # a lawyer of another firm


def _pleading(title: str, caption: str, signer: str, token: str, tail: list[str] = ()) -> bytes:
    """A pleading: the attorney block top left, the court, the title, about 1,200 words, the signature."""
    top = [f"{caption} (SBN 200)", "Example Law Group", "Attorneys for the party", "SUPERIOR COURT OF CALIFORNIA"]
    body = [" ".join(f"word{token}{i % 13}" for i in range(40))] * 30
    return W.docx([*top, title, *body, "Respectfully submitted,", f"By: /s/ {signer}", signer, *tail])


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    add = w.add
    add(
        "M01",
        "C1",
        "Complaint for Damages - FINAL.docx",
        _pleading("COMPLAINT", AVERY, AVERY, "c1"),
        "2026-05-01T00:00:00Z",
    )
    add("M02", "C2", "First Amended Complaint.docx", _pleading("FIRST AMENDED COMPLAINT", BLAIR, BLAIR, "c2"), "2026-05-02T00:00:00Z")  # fmt: skip
    # The other side's complaint on a matter our attorney is responsible for, our attorney only on its service list.
    opp = _pleading("COMPLAINT", OFF, OFF, "c3", tail=["PROOF OF SERVICE", f"{AVERY}, Esq.", "Example Law Group"])
    add("M04", "C3", "Complaint.docx", opp, "2026-05-03T00:00:00Z")
    add("M03", "X1", "Cross-Complaint.docx", _pleading("CROSS-COMPLAINT", CASEY, CASEY, "x1"), "2026-05-04T00:00:00Z")
    add("M03", "A1", "Answer to Complaint.docx", _pleading("ANSWER", CASEY, CASEY, "a1"), "2026-05-05T00:00:00Z")
    add("M01", "CD", "Complaint DRAFT.docx", _pleading("COMPLAINT", AVERY, AVERY, "cd"), "2026-09-01T00:00:00Z")
    add("M01", "CR", "Complaint redline v2.docx", _pleading("COMPLAINT", AVERY, AVERY, "cr"), "2026-09-02T00:00:00Z")
    # The Operator's own filed complaint draft: created and written by it, in the seat's write record.
    ours = _pleading("COMPLAINT", AVERY, AVERY, "op")
    add("M02", "OPC", "Complaint final.docx", ours, "2026-08-01T00:00:00Z", "U-op")
    w.record([
        ("r1", "2026-07-01T00:00:00Z", "", {"phase": "result", "method": "POST", "path": "/matters/M02/documents/files", "returned_id": "OPC", "status": 200}),
        ("r2", "2026-07-01T00:00:01Z", W.sha(ours), {"phase": "result", "method": "PUT", "path": "/matters/M02/documents/files/OPC/content", "status": 200}),
    ])  # fmt: skip
    return w


def _keeper(world: W.World, seat: Any, **kw: Any) -> K.Keeper:
    return K.Keeper(seat, S.home(world.root / "wr"), log=lambda _m: None, **kw)


def _state(world: W.World) -> dict[str, Any]:
    return S.read_json(S.home(world.root / "wr") / "pass.json", {})


def _verdict(world: W.World, kind: str, fid: str) -> dict[str, Any]:
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    tag = next(k.rsplit("|", 1)[1] for k in verdicts)
    return verdicts.get(P.key(kind, {"id": fid, "versionId": f"v-{fid}"}, tag)) or {}


def test_a_complaint_the_firm_filed_is_stocked_for_its_attorney_and_the_other_sides_is_skipped(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: before 2026-12-22 the keeper had no complaint rule and the library no complaint slot, so the
    firm's filed complaints never reached it and a complaint was drafted from none."""
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok", _state(world)
    held = {(e["file_id"], e["kind"], e["attorney"]) for e in world.examples}
    assert ("C1", "complaint", AVERY.casefold()) in held
    assert ("C2", "complaint", BLAIR.casefold()) in held
    assert ("X1", "cross_complaint", CASEY.casefold()) in held  # its own slot, never a complaint
    assert ("A1", "answer", CASEY.casefold()) in held
    assert world.refused == []  # the broker verb's own registry takes every new slot
    for fid in ("C3", "CD", "CR", "OPC"):
        assert fid not in world.submitted
    # The other side's: no roster attorney signs it or heads it, though ours is on its service list and the matter.
    assert _verdict(world, "complaint", "C3")["code"] == "no_roster_signer"
    assert _verdict(world, "complaint", "OPC")["code"] == "operator_paper"
    assert not _verdict(world, "complaint", "X1") and not _verdict(world, "complaint", "A1")
    counts = _state(world)["counts"]
    assert counts["not_final"] >= 2  # the draft and the redline, never downloaded
    assert _state(world)["kinds"] == sorted(K._all_kinds())


def test_a_kind_ruled_after_the_last_pass_runs_at_the_next_tick_without_a_reset(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A complete pass that did not cover a kind (it had no rule then) is not fresh: the next tick stocks the new
    kind, judging only its files; the other kinds' verdicts are kept."""
    repo = world.root / "repo"
    (repo / "operator" / "ops-machine").mkdir(parents=True)
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(
        json.dumps(
            {"workspaces": {"x": {"app": "ops-x", "seat_app": "hermes-x", "workrunner": {"stock_keeper": True}}}}
        )
    )
    monkeypatch.setenv("OPS_REPO", str(repo))
    seat = W.seat(world, monkeypatch)
    from jobs.firmbase import own_papers

    old = tuple(k for k in own_papers.kinds() if k != "complaint")
    monkeypatch.setattr(own_papers, "kinds", lambda: old)  # the code before the complaint's rule
    monkeypatch.setattr(K, "rules_digest", lambda: "rules-before-it")
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert "C1" not in world.submitted
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"
    monkeypatch.undo()  # the release with the complaint rule
    monkeypatch.setenv("OPS_REPO", str(repo))
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    seat = W.seat(world, monkeypatch)
    before = set(S.read_json(S.home(world.root / "wr") / "verdicts.json", {}))
    world.calls.clear()
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert {"C1", "C2"} <= set(world.submitted)
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert before <= set(verdicts)  # nothing reset: every earlier verdict kept
    # Only the new kind's files were judged as candidates (a key with no kind is a held example's re-check).
    assert {k.split("|", 1)[0] for k in set(verdicts) - before} == {"complaint", ""}
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"


def test_a_pass_for_one_kind_covers_that_kind_alone(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat, kinds=("complaint",)).run() == "ok"
    assert set(world.submitted) == {"C1", "C2"}
    assert _state(world)["kinds"] == ["complaint"]
    assert K.fresh(world.root / "wr", _state(world)["complete_at"] + 1, ("complaint",))
    assert not K.fresh(world.root / "wr", _state(world)["complete_at"] + 1)  # the next tick runs every kind


def test_a_seat_that_does_not_know_a_kind_judges_none_of_it_and_keeps_nothing(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A seat on an image before the kind's release: nothing is downloaded or kept for it, the pass says which
    kind waited, and the pass is not fresh, so the kind is judged once the seat knows it."""
    from jobs.firmbase import own_papers
    from jobs.library_setup import stock

    seat = W.seat(world, monkeypatch)
    # The seat's script reads the slots from the seat's own package (``stock.EXAMPLE_KINDS`` when it runs), one
    # without the complaint's; the workspace's newer code still asks for every kind.
    every = own_papers.kinds()
    monkeypatch.setattr(own_papers, "kinds", lambda: every)
    monkeypatch.setattr(stock, "EXAMPLE_KINDS", tuple(k for k in stock.EXAMPLE_KINDS if k != "complaint"))
    keeper = _keeper(world, seat)
    assert keeper.run() == "ok"
    assert keeper.counts[SEAT_BEHIND] >= 3 and "C1" not in world.submitted
    assert not _verdict(world, "complaint", "C1")
    assert _state(world)["behind"] == ["complaint"] and "complaint" not in _state(world)["kinds"]
    assert "STOCKSEATBEHIND complaint" in S.health_lines(world.root / "wr", True)
    assert not K.fresh(world.root / "wr", _state(world)["complete_at"] + 1)
    monkeypatch.undo()  # the seat takes the release: the next pass judges and stocks the complaints
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    path = S.home(world.root / "wr") / "pass.json"
    S.write_json(path, {**_state(world), "started": 0})
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok"
    assert {"C1", "C2"} <= set(world.submitted) and _state(world)["behind"] == []


def test_health_names_each_slot_with_no_rule_and_why() -> None:
    lines = S.health_lines(Path("/nonexistent-keeper-home"), True)
    unruled = sorted(ln for ln in lines if ln.startswith("STOCKUNRULED "))
    assert unruled == [
        "STOCKUNRULED demand_letter.litigation variant_not_read_from_paper",
        "STOCKUNRULED demand_letter.pre_suit variant_not_read_from_paper",
    ]
    assert lines[-1] == "STOCKLISTED"
