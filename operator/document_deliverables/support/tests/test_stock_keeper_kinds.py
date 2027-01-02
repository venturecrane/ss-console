"""The library keeper's kinds (2026-12-22): code stocks only the kinds a cheap name rule reads; every other slot
(a complaint, a letter, an answer) is named with its reason and left to a reader, never to a rule. A kind whose
rule is new is stocked by the next tick; a seat that does not know a kind is retried with no re-listing; one paper
never fills two slots. The keeper's own seat scripts run on an invented firm (stock_world.py); every name, id and
word here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the tasks venv's")
pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the tasks venv's")

from document_deliverables.library.keeper import stock_keeper as K, stock_keeper_state as S, stock_plan as P
from document_deliverables.seat.calls import seat_stock
from document_deliverables.seat.calls.seat_stock_scripts import SEAT_BEHIND
from document_deliverables.support.tests import stock_world as W

AVERY = W.ATTORNEYS[0]
MEMOS = {f"E{a}{n}" for a in range(3) for n in range(2)}


def _pleading(title: str, signer: str, token: str) -> bytes:
    top = [f"{signer} (SBN 200)", "Example Law Group", "Attorneys for the party", "SUPERIOR COURT OF CALIFORNIA"]
    body = [" ".join(f"word{token}{i % 13}" for i in range(40))] * 30
    return W.docx([*top, title, *body, "Respectfully submitted,", f"By: /s/ {signer}", signer])


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> W.World:
    w = W.firm(tmp_path)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    w.add(
        "M01", "C1", "Complaint for Damages - FINAL.docx", _pleading("COMPLAINT", AVERY, "c1"), "2026-05-01T00:00:00Z"
    )
    w.add("M02", "L1", "Meet and Confer Letter.docx", _pleading("RE: DISCOVERY", AVERY, "l1"), "2026-05-02T00:00:00Z")
    return w


def _keeper(world: W.World, seat: Any, **kw: Any) -> K.Keeper:
    return K.Keeper(seat, S.home(world.root / "wr"), log=lambda _m: None, **kw)


def _state(world: W.World) -> dict[str, Any]:
    return S.read_json(S.home(world.root / "wr") / "pass.json", {})


def _switched_on(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = world.root / "repo"
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    ws = {"app": "ops-x", "seat_app": "hermes-x", "workrunner": {"stock_keeper": True}}
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps({"workspaces": {"x": ws}}))
    monkeypatch.setenv("OPS_REPO", str(repo))


def test_code_never_stocks_a_kind_a_reader_judges(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: a name rule for the new kinds took the other side's letters and answers, a court's order and a
    memo about a complaint as ours. Those kinds are a reader's: code judges none of their files."""
    assert _keeper(world, W.seat(world, monkeypatch)).run() == "ok", _state(world)
    assert "C1" not in world.submitted and "L1" not in world.submitted
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert not [k for k in verdicts if k.split("|", 1)[0] in ("complaint", "letter")]
    assert MEMOS <= set(world.submitted)
    assert _state(world)["kinds"] == sorted(K._all_kinds()) and _state(world)["whole"] is True


def test_a_kind_ruled_after_the_last_pass_runs_at_the_next_tick_without_a_reset(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A complete pass under other rules (here: before the memo's) is not fresh: the next tick stocks the new
    kind, judging only its files; the other kinds' verdicts are kept."""
    from tasks.firmbase import own_papers

    _switched_on(world, monkeypatch)
    seat = W.seat(world, monkeypatch)
    old = tuple(k for k in own_papers.kinds() if k != "memo")
    monkeypatch.setattr(own_papers, "kinds", lambda: old)  # the code before the memo's rule
    monkeypatch.setattr(K, "rules_digest", lambda: "rules-before-it")
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert not MEMOS & set(world.submitted)
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"
    monkeypatch.undo()  # the release with the memo's rule
    _switched_on(world, monkeypatch)
    monkeypatch.setattr(seat_stock, "CHUNK", 7)
    seat = W.seat(world, monkeypatch)
    before = set(S.read_json(S.home(world.root / "wr") / "verdicts.json", {}))
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert MEMOS <= set(world.submitted)
    verdicts = S.read_json(S.home(world.root / "wr") / "verdicts.json", {})
    assert before <= set(verdicts)  # nothing reset: every earlier verdict kept
    # Only the new kind's files were judged as candidates (a key with no kind is a held example's re-check).
    assert {k.split("|", 1)[0] for k in set(verdicts) - before} <= {"memo", ""}
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"


def test_a_pass_for_one_kind_covers_that_kind_alone(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    seat = W.seat(world, monkeypatch)
    assert _keeper(world, seat, kinds=("memo",)).run() == "ok"
    assert set(world.submitted) == MEMOS
    assert _state(world)["kinds"] == ["memo"]
    assert K.fresh(world.root / "wr", _state(world)["complete_at"] + 1, ("memo",))
    assert not K.fresh(world.root / "wr", _state(world)["complete_at"] + 1)  # the next tick runs every kind


def test_a_seat_that_does_not_know_a_kind_is_retried_with_no_relisting(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A seat on an image before a kind's release: nothing of it is downloaded or kept, the pass says which kind
    waited, and each later tick retries that kind alone from the listings it has.

    FALSIFIER: a pass with a kind behind was not fresh, so every hourly tick began a whole pass and listed every
    Open and Pending matter again until the seat took the release."""
    from tasks.firmbase import own_papers
    from tasks.library_setup import stock

    _switched_on(world, monkeypatch)
    seat = W.seat(world, monkeypatch)
    every = own_papers.kinds()
    monkeypatch.setattr(own_papers, "kinds", lambda: every)
    # The seat's script reads the slots from the seat's own package, one without the memo's.
    monkeypatch.setattr(stock, "EXAMPLE_KINDS", tuple(k for k in stock.EXAMPLE_KINDS if k != "memo"))
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert not MEMOS & set(world.submitted)
    assert _state(world)["behind"] == ["memo"] and "memo" not in _state(world)["kinds"]
    assert "STOCKSEATBEHIND memo" in S.health_lines(world.root / "wr", True)
    assert K.behind_retry(world.root / "wr", _state(world)["complete_at"] + 1) == ("memo",)
    at = _state(world)["complete_at"]
    world.calls.clear()
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"  # the next tick: still behind
    assert "listing" not in world.calls and "matters" not in world.calls
    assert _state(world)["complete_at"] == at and _state(world)["behind"] == ["memo"]
    monkeypatch.setattr(stock, "EXAMPLE_KINDS", (*stock.EXAMPLE_KINDS, "memo"))  # the seat takes the release
    world.calls.clear()
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "ok"
    assert "listing" not in world.calls
    assert MEMOS <= set(world.submitted) and _state(world)["behind"] == [] and _state(world)["whole"] is True
    assert K.keep(world.root / "wr", "hermes-x", False, 10**6, seat=seat) == "fresh"


def test_one_paper_is_never_planned_under_two_kinds(monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: the plan of each kind read the slots held before the pass, never the ones the kinds before it
    had just planned, so a file two kinds' rules both took was submitted twice in one pass."""
    from tasks.firmbase import own_papers

    row = {"id": "F1", "versionId": "v1", "name": "Both.docx", "matter_id": "M1"}
    monkeypatch.setattr(own_papers, "candidates", lambda kind, rows, counts=None: [row])

    def pick(kind: str) -> dict[str, Any]:
        p = dict(kind=kind, set_type=None, attorney_name=AVERY, attorney_key=AVERY.casefold(), file_id="F1",
                 matter_id="M1", version="v1", sha256="a" * 64, saved="2026-01-01", words=900, size=1000)  # fmt: skip
        return {"code": "pick", "ours": False, "ours_code": "firm_by_record", "pick": p}

    verdicts = {P.key(k, row, "t"): pick(k) for k in ("memo", "depo_outline")}
    ctx = P.Context([AVERY], {}, None, {}, {}, "t", True, "")
    got = P.planned([row], {}, verdicts, {}, {}, ctx, {}, ("memo", "depo_outline"))
    assert [p["kind"] for p in got] == ["memo"]


def test_health_names_each_slot_with_no_rule_and_why() -> None:
    from tasks.firmbase import hunt_rules

    lines = S.health_lines(Path("/nonexistent-keeper-home"), True)
    unruled = {ln.split()[1]: ln.split()[2] for ln in lines if ln.startswith("STOCKUNRULED ")}
    assert unruled["demand_letter.pre_suit"] == "variant_not_read_from_paper"
    assert unruled["complaint"] == unruled["letter"] == hunt_rules.JUDGED_BY_READER
    assert SEAT_BEHIND not in " ".join(lines) and lines[-1] == "STOCKLISTED"
