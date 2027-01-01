"""The handed request switch reads the same in each spelling, in each file, by each program that reads it.

A file published before 2026-12-31 says the switch the older way, and the vault keeps it until the next publish.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
ROOTS = [OPERATOR / p for p in ("", "hermes-smd-overlay", "connectors/_contract", "runners/tasks")]
sys.path[:0] = [str(p) for p in ROOTS if str(p) not in sys.path]

from shared import work_kind_proofs  # noqa: E402 - the path is set just above
from tasks import work_kind_proof  # noqa: E402 - the path is set just above

HEAD = "schema: 1\nlanes: {}\nrevoked: []\n"
NEW = HEAD + "# why the firm has it\nhanded_reasons: [request, no_reply]\nhanded_options: [whole_email]\n"
OLD = NEW.replace("handed_", "handover_")
BOTH = NEW + "handover_reasons: [request, no_reply]\nhandover_options: [whole_email]\n"


def _file(at: Path, text: str) -> Path:
    at.write_text(text, encoding="utf-8")
    return at


@pytest.mark.parametrize("text", [NEW, OLD, BOTH], ids=["new", "old", "both"])
def test_the_seat_hears_the_switch_in_either_spelling(tmp_path: Path, text: str) -> None:
    _file(tmp_path / work_kind_proofs.AUTHORED_NAME, text)
    assert work_kind_proofs.hands_over_requests(tmp_path) is True
    _file(tmp_path / work_kind_proofs.AUTHORED_NAME, text.replace("request, ", ""))
    assert work_kind_proofs.hands_over_requests(tmp_path) is False


def test_every_spelling_passes_the_check_that_guards_the_vault(tmp_path: Path) -> None:
    for name, text in (("new", NEW), ("old", OLD), ("copy", BOTH)):
        assert work_kind_proof.validate(_file(tmp_path / f"{name}.yaml", text)) == [], name
    split = NEW + "handover_reasons: []\n"
    assert work_kind_proof.validate(_file(tmp_path / "split.yaml", split)), "two keys that disagree are refused"
