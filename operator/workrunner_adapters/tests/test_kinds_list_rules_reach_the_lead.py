"""A signer's rule kept for a kind on the firm's one list is laid for the one who makes that kind (2026-12-23).

The rules store keeps a rule for every kind on ``operator/contracts/document-kinds.yaml``. Keeping it is half the
claim; the other half is that the reader named for the kind in ``rules_read_by`` actually lays it. These tests take
the kinds from the generated list (never a typed name) and drive the real readers: ``firm_rules.for_lead`` and the
seat's ``rules`` call for the workspace's lead, and ``handover_job.lay_out`` for the medical chronology lane. A reader
that stops laying a kind's rules fails here. Every name and rule is invented.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from workrunner_adapters import firm_rules, handover_job
from workrunner_adapters.seat_calls import RealSeat
from workrunner_adapters.tests.test_handover_job import OWED, FakeSeat

OPERATOR = Path(__file__).resolve().parents[2]
SIGNER = "Avery Quill"


def _kinds_list() -> ModuleType:
    """The generated list (stdlib only), read from the jobs copy so this venv needs no overlay install."""
    spec = importlib.util.spec_from_file_location("kinds_list_copy", OPERATOR / "runners/jobs/jobs/kinds_list.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


KL = _kinds_list()
LEAD_ONLY = [k for k in KL.KEYS if KL.PRODUCED_BY[k] == ("workspace_lead",)]
CHRONOLOGY = [k for k in KL.KEYS if "chronology_job" in KL.PRODUCED_BY[k]]


def _rule(rule_id: str, kind: str, words: str, attorney: str | None = SIGNER) -> dict[str, Any]:
    rule = {"rule_id": rule_id, "text": words, "wording": [words], "doc_kinds": [kind]}
    return rule | ({"attorney": attorney} if attorney else {})


def _other(kind: str) -> str:
    """Another kind on the list, so a rule for it must not be laid as this kind's."""
    return next(k for k in KL.KEYS if k != kind)


def _stores(kind: str, attorney: str = SIGNER) -> tuple[dict[str, bytes], str, str]:
    mine, theirs = f"Number each {kind} paragraph twice.", f"Never shade the {_other(kind)} caption."
    rules = [_rule("r1", kind, mine, attorney), _rule("r2", _other(kind), theirs, attorney)]
    wording = {"schema_version": 1, "rules": rules}
    return {"wording": json.dumps(wording).encode(), "layout": json.dumps({"rules": []}).encode()}, mine, theirs


def test_the_lists_are_the_registrys_and_not_empty() -> None:
    """FALSIFIER: an empty selection would make every test below pass by testing nothing."""
    assert LEAD_ONLY and CHRONOLOGY
    for kind in LEAD_ONLY:
        assert KL.RULES_READ_BY["workspace_lead"] == ("workrunner_adapters/firm_rules.py",)


@pytest.mark.parametrize("kind", LEAD_ONLY)
def test_a_lead_only_kinds_rule_is_laid_by_for_lead_and_anothers_is_not(kind: str) -> None:
    stores, mine, theirs = _stores(kind)
    text, told = firm_rules.for_lead(kind, stores, SIGNER, None)
    own = text.split(firm_rules.OTHER_KINDS[:30])[0]
    assert told["rules"] == 1 and mine in own
    assert theirs not in own  # another kind's rule is under the other kinds, never as this kind's


@pytest.mark.parametrize("kind", LEAD_ONLY)
@pytest.mark.parametrize("every", [False, True])
def test_the_seats_rules_call_writes_a_lead_only_kinds_rule_for_its_signer(
    kind: str, every: bool, tmp_path: Path
) -> None:
    """The seat call the handover path makes (``seat("rules", ...)``), with the signer the matter names."""
    stores, mine, theirs = _stores(kind)
    files = {f"{n}.json": blob for n, blob in stores.items()}
    seat = RealSeat("hermes-example", OPERATOR.parent, log=lambda _line: None)
    seat._read_file = lambda path: files.get(Path(path).name)  # type: ignore[method-assign]
    dest = tmp_path / "rules.txt"
    whose = {"key": "avery quill", "name": SIGNER, "source": "matter"}
    assert seat("rules", {"kind": kind, "dest": str(dest), "whose": whose, "every": every})["ok"]
    own = dest.read_text(encoding="utf-8").split(firm_rules.OTHER_KINDS[:30])[0]
    assert mine in own and theirs not in own


MATTER_ATTORNEY = "Pat Asker"  # the matter attorney FakeSeat's ``matter_attorney`` answers with


class _StoreSeat(FakeSeat):
    """FakeSeat whose ``rules`` call is the real seat's, over a store of this test's."""

    def __init__(self, stores: dict[str, bytes], **kw: Any) -> None:
        super().__init__(**kw)
        files = {f"{n}.json": blob for n, blob in stores.items()}
        self.real = RealSeat("hermes-example", OPERATOR.parent, log=lambda _line: None)
        self.real._read_file = lambda path: files.get(Path(path).name)  # type: ignore[method-assign]

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "rules":
            return self.real(op, args)
        return super().__call__(op, args)


@pytest.mark.parametrize("lane", sorted(handover_job.LANE_KINDS))
def test_a_handed_lane_lays_its_kinds_rules_for_the_matters_attorney(lane: str, tmp_path: Path) -> None:
    """The medical chronology lane (and the demand lane beside it): its kind is one on the list, and a rule kept for
    it reaches the lead's rules.txt while another kind's does not."""
    kind = handover_job.LANE_KINDS[lane]
    assert kind in KL.KEYS
    stores, mine, theirs = _stores(kind, MATTER_ATTORNEY)
    seat = _StoreSeat(stores, words="Please update the summary.")
    row = {**seat("handover_row", {"owed_id": OWED})["row"], "envelope": {"lane": lane}}
    row["envelope"]["request_text"] = "Please update the summary."
    assert handover_job.lay_out(seat, row, tmp_path / "inputs")["ok"]
    text = (tmp_path / "inputs" / "rules.txt").read_text(encoding="utf-8")
    assert mine in text and theirs not in text


def test_the_chronology_kind_is_the_lanes() -> None:
    """FALSIFIER: a lane kind renamed away from the list's would lay a kind no rule is kept for."""
    assert handover_job.LANE_KINDS["medchron"] in CHRONOLOGY
