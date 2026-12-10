"""Piece 0's scorer (``handover_score.py``): code scores the check against real wrong results and delivered
originals. Here every case is invented (``packs/law_ca/tests/revise_support.py``); the real ones are the
firm's kept cases, on its workspace."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from packs.general.handover import checks as checks_mod
from packs.law_ca.tests import revise_support as docs
from records_contract.filing_check import Checks
from workrunner_adapters import handover_score

CLEAN = {"findings": []}
LEFT = {"findings": [{"code": "left_undone", "file": "wrong-1.docx"}]}


def _case(root: Path, name: str, *, wrong_check: dict | None = LEFT, final_check: dict | None = CLEAN,
          label: str | None = "left_undone") -> Path:  # fmt: skip
    case = root / name
    case.mkdir(parents=True)
    (case / "request.txt").write_text("Please change the answer to number 5 to Yes.")
    (case / "prior.docx").write_bytes(docs.responses())
    (case / "final.docx").write_bytes(docs.responses())
    (case / "wrong-1.docx").write_bytes(docs.brief())
    if label is not None:
        (case / "label-wrong-1.json").write_text(json.dumps({"code": label}))
    for stem, verdict in (("final", final_check), ("wrong-1", wrong_check)):
        if verdict is not None:
            (case / f"check-{stem}.json").write_text(json.dumps(verdict))
    return case


@pytest.fixture
def merged(monkeypatch):
    """The shared check's parts as they will be once #4496 and #4508 merge: here, passing stand-ins."""
    parts = Checks(format=lambda n, d, e: [], marks=lambda d: [])
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex: parts)


def test_the_bar_is_every_wrong_refused_and_every_original_accepted(tmp_path, merged) -> None:
    _case(tmp_path, "c1")
    _case(tmp_path, "c2")
    counts = handover_score.score(tmp_path, "law_ca")
    assert handover_score.passed(counts)
    assert handover_score.line(counts, "law_ca").startswith("HANDOVER_SCORE PASS wrong=2 wrong_refused=2")
    assert handover_score.main([str(tmp_path)]) == 0


@pytest.mark.parametrize(
    "over",
    [
        {"wrong_check": CLEAN},  # one wrong result accepted
        {"final_check": LEFT},  # one delivered original refused
        {"label": None},  # a wrong result read first and fitting no code: the list is short
        {"label": "looked_odd"},
        {"wrong_check": None},  # not read: a miss, never a pass
    ],
)
def test_one_miss_fails_the_piece(tmp_path, merged, over) -> None:
    """FALSIFIER: score an unread or an unlabelled case as passing and the piece passes on nothing."""
    _case(tmp_path, "c1")
    _case(tmp_path, "c2", **over)
    assert not handover_score.passed(handover_score.score(tmp_path, "law_ca"))
    assert handover_score.main([str(tmp_path)]) == 1


def test_while_the_shared_check_is_unmerged_every_original_is_refused_and_it_says_so(tmp_path, monkeypatch) -> None:
    """The pack supplies neither part (as before #4496 and #4508 merge), whatever has merged since."""
    monkeypatch.setattr(checks_mod, "pack_checks", lambda pack, ex: Checks())
    _case(tmp_path, "c1")
    counts = handover_score.score(tmp_path, "law_ca")
    assert counts["originals_refused"] == 1 and not handover_score.passed(counts)
    assert "shared_check=unavailable:format,marks" in handover_score.line(counts, "law_ca")


def test_no_cases_is_a_fail_never_a_pass(tmp_path, merged) -> None:
    assert not handover_score.passed(handover_score.score(tmp_path, "law_ca"))
