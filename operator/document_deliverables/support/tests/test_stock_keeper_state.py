"""The library keeper's store, switch and health lines (stock_keeper_state.py), with nothing but the standard
library: the hourly triage reads these lines on every workspace. Every id here is invented."""

from __future__ import annotations

import json
from pathlib import Path

from tasks.firmbase import own_papers

from document_deliverables.support import stock_keeper as K
from document_deliverables.support import stock_keeper_state as S


def _repo(tmp_path: Path, workrunner: dict) -> Path:
    d = tmp_path / "repo" / "operator" / "ops-machine"
    d.mkdir(parents=True)
    entry = {"app": "ops-x", "seat_app": "hermes-x", "workrunner": workrunner}
    (d / "workspaces.json").write_text(json.dumps({"workspaces": {"x": entry}}))
    return tmp_path / "repo"


def test_the_switch_is_off_unless_it_says_true(tmp_path: Path) -> None:
    assert not S.switched_on(_repo(tmp_path / "a", {}), "hermes-x")
    assert not S.switched_on(_repo(tmp_path / "b", {"stock_keeper": False}), "hermes-x")
    assert not S.switched_on(_repo(tmp_path / "c", {"stock_keeper": "yes"}), "hermes-x")
    assert S.switched_on(_repo(tmp_path / "d", {"stock_keeper": True}), "hermes-x")
    assert not S.switched_on(tmp_path / "nowhere", "hermes-x")


def test_the_keeper_switch_is_a_plain_yes_or_no_where_a_workspace_sets_it() -> None:
    """SMD turns it on per workspace (docs/runbooks/operator/finisher.md); absent is off, and the value read from the
    real registry is what ``switched_on`` answers for that workspace's seat."""
    repo = Path(__file__).resolve().parents[4]
    reg = repo / "operator" / "ops-machine" / "workspaces.json"
    for entry in json.loads(reg.read_text())["workspaces"].values():
        set_to = (entry.get("workrunner") or {}).get(S.SWITCH)
        assert set_to in (None, True, False)
        assert S.switched_on(repo, entry["seat_app"]) is (set_to is True)


#: The slots the keeper names with no rule, with the reason the code gives: printed on every reading.
UNRULED = [f"STOCKUNRULED {k} {why}" for k, why in own_papers.unruled().items()]


def test_health_off_never_run_and_running(tmp_path: Path) -> None:
    assert S.health_lines(tmp_path, False) == ["STOCKRUN 0 off", "STOCKLISTED"]
    assert S.health_lines(tmp_path, True) == [
        "STOCKRUN 0 not_run",
        *UNRULED,
        "STOCKUNCHECKED 0",
        "STOCKUNLISTED 0",
        "STOCKLISTED",
    ]
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 5.0, "code": "running", "complete_at": 1700000000})
    assert S.health_lines(tmp_path, True) == [
        "STOCKRUN 1700000000 running",
        *UNRULED,
        "STOCKUNCHECKED 0",
        "STOCKUNLISTED 0",
        "STOCKLISTED",
    ]


def test_health_prints_every_bad_example_and_never_drops_one(tmp_path: Path) -> None:
    bad = [
        {"kind": "memo", "file_id": "F-1", "code": "operator_created"},
        {"kind": "Memo Of Names", "file_id": "a b", "code": None},
    ]
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 0, "code": "ok", "complete_at": 9, "bad": bad})
    assert S.health_lines(tmp_path, True) == [
        "STOCKRUN 9 ok",
        *UNRULED,
        "STOCKBAD memo F-1 operator_created",
        "STOCKBAD unknown unknown unknown",
        "STOCKUNCHECKED 0",
        "STOCKUNLISTED 0",
        "STOCKLISTED",
    ]


def test_health_counts_the_held_examples_it_could_not_check(tmp_path: Path) -> None:
    """FALSIFIER: a held example with no source matter and no listing row was skipped in silence."""
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 0, "code": "ok", "complete_at": 9, "unchecked": 2})
    assert "STOCKUNCHECKED 2" in S.health_lines(tmp_path, True)
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 0, "code": "ok", "complete_at": 9, "unchecked": "x"})
    assert "STOCKUNCHECKED 0" in S.health_lines(tmp_path, True)


def test_health_command_makes_no_seat_call_and_says_off(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("OPS_REPO", str(_repo(tmp_path, {})))
    assert K.main(["health", str(tmp_path / "wr"), "--seat-app", "hermes-x"]) == 0
    assert capsys.readouterr().out.split() == ["STOCKRUN", "0", "off", "STOCKLISTED"]


def test_a_fresh_pass_is_fresh_for_twenty_hours(tmp_path: Path) -> None:
    whole = {"whole": True, "rules": K.rules_digest()}
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 0, "complete_at": 1000, **whole})
    assert K.fresh(tmp_path, 1000 + K.FRESH_S - 1)
    assert not K.fresh(tmp_path, 1000 + K.FRESH_S)
    S.write_json(S.home(tmp_path) / "pass.json", {"started": 2000, "complete_at": 1000, **whole})
    assert not K.fresh(tmp_path, 1001)  # a pass under way goes on


def test_a_pass_under_other_rules_or_of_one_kind_is_not_fresh(tmp_path: Path) -> None:
    """A rule added (or changed) since the last pass, a record from before rules were recorded, or a pass of one
    kind: the next tick runs a pass. Decided from the rules file's bytes, with no import of the rules' code."""
    path = S.home(tmp_path) / "pass.json"
    for record in ({"rules": "0" * 16, "whole": True}, {}, {"rules": K.rules_digest(), "whole": False}):
        S.write_json(path, {"started": 0, "complete_at": 1000, "kinds": ["memo"], **record})
        assert not K.fresh(tmp_path, 1001), record
    assert K.fresh(tmp_path, 1001, ("memo",)) and not K.fresh(tmp_path, 1001, ("letter",))


def test_purge_and_probe_cover_both_folders(tmp_path: Path) -> None:
    for dry in (False, True):
        root = S.home(tmp_path, dry)
        S.write_json(root / "listing" / "M-9.json", {"rows": [{"id": "F1", "name": "x"}]})
        S.write_json(root / "listing" / "M-8.json", {"rows": [{"id": "F2"}]})
        S.write_json(root / "listed.json", {"M-9": 1, "M-8": 1})
        S.write_json(root / "verdicts.json", {"k|F1|v": {"matter_id": "M-9"}, "k|F2|v": {"matter_id": "M-8"}})
        S.write_json(root / "record.json", {"rows": [{"path": "/matters/M-9/documents/files"}], "cursor": ["", ""]})
        S.write_json(
            root / "matters.json", {"matters": [{"id": "M-9"}, {"id": "M-8"}], "library": {"matter_id": "M-9"}}
        )
    assert len(S.probe(tmp_path, "M-9")) == 10
    S.purge(tmp_path, "M-9")
    assert S.probe(tmp_path, "M-9") == []
    assert S.read_json(S.home(tmp_path) / "listed.json", {}) == {"M-8": 1}
    assert S.probe(tmp_path, "M-8")
    S.remove_all(tmp_path)
    assert not S.home(tmp_path).exists() and not S.home(tmp_path, True).exists()


def test_a_second_run_does_not_take_the_lock(tmp_path: Path) -> None:
    with S.locked(tmp_path / "k") as first:
        with S.locked(tmp_path / "k") as second:
            assert first and not second


def test_the_examples_off_mark_is_in_the_overlays_own_refusal() -> None:
    """The keeper stops on a seat that takes no examples by this mark in the refusal's words."""
    from establish_intake.library_accept import EXAMPLES_HELD

    assert K.EXAMPLES_OFF_MARK in EXAMPLES_HELD
