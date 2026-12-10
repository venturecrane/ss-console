"""A drafting class switched on for the work runner in workspaces.json has a kind in the pack to run it.

Switching on a class the pack cannot do would hold every request of it; this fails before that merges.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml

from workrunner_adapters.seat_job import unbuilt

WORKSPACES = Path(__file__).resolve().parents[2] / "workspaces.json"
CUSTOMERS = Path(__file__).resolve().parents[3] / "customers"
CANDIDATES = Path(__file__).resolve().parents[1] / "candidates.py"
#: A drafting lane key's prefix (jobs/lane_proof.py ``lane_key``): the rest is the class, or revise_<class>.
DRAFTER = "document-drafter."


def test_every_switched_on_work_runner_kind_is_built() -> None:
    spaces = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"]
    enabled = [k for ws in spaces.values() for k in ((ws.get("workrunner") or {}).get("enabled_kinds") or [])]
    assert unbuilt(enabled) == []
    assert unbuilt(["letter", "revise_letter"]) == ["letter", "revise_letter"]  # the check can fail


def _lane_kinds() -> dict[str, str]:
    spec = importlib.util.spec_from_file_location("_candidates_for_parity", CANDIDATES)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before it runs: candidates.py declares dataclasses, which look their module up by name.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return dict(module.LANE_KINDS)


#: Lane keys a seat closed to the workspace on purpose BEFORE the workspace claims their kind: (seat, key) ->
#: why. A request of such a kind waits, and the hourly triage flags it. Remove the entry when the kind is
#: switched on in workspaces.json; the test fails while both hold.
#: The chronology keys: the workspace stopped claiming chronologies on 2026-12-08 (#4467) until its kind makes
#: the firm's short form (docs/runbooks/operator/chronology-short-form.md); a request waits and is finished by
#: hand.
_SHORT_FORM = "the workspace's chronology kind does not yet make the firm's short form (#4467)"
#: The drafting keys: the Captain held the workspace runner on 2026-12-09 (#4500) after two firm complaints
#: about formatting, until every document is checked against the firm's examples before it is filed (#4496).
_RUNNER_HELD = "the workspace runner is held until every document keeps the firm's format (#4500, #4496)"
CLOSED_BEFORE_CLAIMED: dict[tuple[str, str], str] = {
    ("ashton-price", "medical-chronology-maintainer"): _SHORT_FORM,
    ("ashton-price", "medical-chronology-maintainer.update_delivered"): _SHORT_FORM,
    ("ashton-price", "document-drafter.discovery_response"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.mediation_brief"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.memo"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.revise_discovery_response"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.revise_mediation_brief"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.revise_memo"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.discovery_set"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.revise_discovery_set"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.depo_outline"): _RUNNER_HELD,
    ("ashton-price", "document-drafter.revise_depo_outline"): _RUNNER_HELD,
}


def _taken_keys(seat: Path) -> dict[str, str]:
    """The lane keys a seat's authored lane-proofs hand to the work runner (``taken_by: workrunner``), each
    with the work runner's kind for it."""
    doc = yaml.safe_load((seat / "lane-proofs.yaml").read_text(encoding="utf-8")) or {}
    lanes, out = _lane_kinds(), {}
    for item in doc.get("revoked") or []:
        if str(item.get("taken_by") or "") != "workrunner":
            continue
        key = str(item["key"])
        out[key] = key.removeprefix(DRAFTER) if key.startswith(DRAFTER) else lanes.get(key, f"unmapped:{key}")
    return out


def test_the_two_switches_agree_on_every_seat() -> None:
    """The broker routes a kind to the workspace by the seat's lane-proofs (``taken_by: workrunner``,
    workspace_broker/lane_takers.py); the workspace claims only the kinds in workspaces.json
    ``workrunner.enabled_kinds`` (candidates.py). A kind closed on the seat and not claimed by the workspace
    waits with nobody to take it; one claimed and not closed is taken twice. The only difference allowed is
    one named in CLOSED_BEFORE_CLAIMED, with its reason. Review of #4446, 2026-12-08."""
    spaces = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"]
    seats = sorted(p.parent for p in CUSTOMERS.glob("*/lane-proofs.yaml") if not p.parent.name.startswith("_"))
    assert seats, "no seat's lane-proofs found"
    for seat in seats:
        enabled = set(((spaces.get(seat.name) or {}).get("workrunner") or {}).get("enabled_kinds") or [])
        keys = _taken_keys(seat)
        waiting = {kind for key, kind in keys.items() if (seat.name, key) in CLOSED_BEFORE_CLAIMED}
        taken = set(keys.values()) - waiting
        assert taken == enabled - waiting, (
            f"{seat.name}: closed on the seat for the workspace but not claimed {sorted(taken - enabled)}; "
            f"claimed by the workspace but not closed on the seat {sorted(enabled - taken)}"
        )
        assert not waiting & enabled, (
            f"{seat.name}: {sorted(waiting & enabled)} now claimed by the workspace: remove its "
            "CLOSED_BEFORE_CLAIMED entry"
        )
    named = {seat for seat, _key in CLOSED_BEFORE_CLAIMED}
    for seat, key in CLOSED_BEFORE_CLAIMED:
        assert key in _taken_keys(CUSTOMERS / seat), f"{seat}: {key} is no longer closed: remove its entry"
    assert named <= {s.name for s in seats}
    assert set(spaces) <= {s.name for s in seats}, "a workspace with no seat's lane-proofs"


#: The hand-over switch's key in a seat's lane-proofs.yaml (workspace_broker/handover.py ``SWITCH_KEY``).
HANDOVER_KEY = "handover_reasons"


def handover_disagreements(seat: str, proofs: dict, workspace: dict) -> list[str]:
    """Why a seat's hand-over switch may not stand as authored. A reason is on for a seat only while
    that firm's workspace runner is not held (``workrunner.enabled_kinds`` not empty), and only when
    the workspace lists the same reasons (``handover.reasons`` in workspaces.json): a row the seat
    opens that no workspace takes waits for its deadline, and a hand-over is never a way round the
    runner's hold (the design's section 5, #4500)."""
    on = set(proofs.get(HANDOVER_KEY) or [])
    takes = set((workspace.get("handover") or {}).get("reasons") or [])
    out = []
    if on and not (workspace.get("workrunner") or {}).get("enabled_kinds"):
        out.append(f"{seat}: hand-over reasons {sorted(on)} are on while the firm's workspace runner is held")
    if on != takes:
        out.append(f"{seat}: the seat hands over {sorted(on)} and the workspace takes {sorted(takes)}")
    return out


def test_no_hand_over_is_on_while_a_runner_is_held_and_the_two_lists_agree() -> None:
    spaces = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"]
    seats = sorted(p.parent for p in CUSTOMERS.glob("*/lane-proofs.yaml") if not p.parent.name.startswith("_"))
    found = []
    for seat in seats:
        proofs = yaml.safe_load((seat / "lane-proofs.yaml").read_text(encoding="utf-8")) or {}
        found += handover_disagreements(seat.name, proofs, spaces.get(seat.name) or {})
    assert found == []
    # The check can fail: a reason on for a held runner, and lists that differ.
    held = {"workrunner": {"enabled_kinds": []}, "handover": {"reasons": ["change_to_filed"]}}
    assert handover_disagreements("x", {HANDOVER_KEY: ["change_to_filed"]}, held)
    running = {"workrunner": {"enabled_kinds": ["memo"]}}
    assert handover_disagreements("x", {HANDOVER_KEY: ["change_to_filed"]}, running)
    assert handover_disagreements("x", {}, {**running, "handover": {"reasons": ["job_stopped"]}})
    assert (
        handover_disagreements(
            "x", {HANDOVER_KEY: ["job_stopped"]}, {**running, "handover": {"reasons": ["job_stopped"]}}
        )
        == []
    )
