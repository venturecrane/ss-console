"""The handed request switch reads the same in each spelling, in each file, by each program that reads it.

The firm's authored proofs are published twice until no seat runs a release that knows only the older name
(``scripts/lib/kind-proofs-publish.sh``).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

OPERATOR = Path(__file__).resolve().parents[2]
ROOTS = [OPERATOR / p for p in ("", "hermes-smd-overlay", "connectors/_contract", "runners/tasks")]
sys.path[:0] = [str(p) for p in ROOTS if str(p) not in sys.path]

from shared import work_kind_proofs  # noqa: E402 - the path is set just above
from tasks import work_kind_proof  # noqa: E402 - the path is set just above

HEAD = "schema: 1\nlanes: {}\nrevoked: []\n"
NEW = HEAD + "# why the firm has it\nhanded_reasons: [request, no_reply]\nhanded_options: [whole_email]\n"
OLD = NEW.replace("handed_", "handover_")


def _file(at: Path, text: str) -> Path:
    at.write_text(text, encoding="utf-8")
    return at


@pytest.mark.parametrize("text", [NEW, OLD, work_kind_proof.older_copy(NEW)], ids=["new", "old", "both"])
def test_the_seat_hears_the_switch_in_either_spelling(tmp_path: Path, text: str) -> None:
    _file(tmp_path / work_kind_proofs.AUTHORED_NAME, text)
    assert work_kind_proofs.hands_over_requests(tmp_path) is True
    _file(tmp_path / work_kind_proofs.AUTHORED_NAME, text.replace("request, ", "").replace("- request\n", ""))
    assert work_kind_proofs.hands_over_requests(tmp_path) is False


def test_the_older_copy_carries_each_switch_under_both_keys_and_nothing_else_changes() -> None:
    """MUTATION: publish the reviewed file under both names and a seat on the release before hands nothing over."""
    copy = work_kind_proof.older_copy(NEW)
    said, reviewed = yaml.safe_load(copy), yaml.safe_load(NEW)
    assert said["handover_reasons"] == said["handed_reasons"] == reviewed["handed_reasons"]
    assert said["handover_options"] == said["handed_options"] == ["whole_email"]
    assert {k: v for k, v in said.items() if not k.startswith("handover_")} == reviewed
    assert copy.startswith(NEW)  # the reviewed words are all there
    assert work_kind_proof.older_copy(HEAD) == HEAD and work_kind_proof.older_copy(OLD) == OLD


def test_both_copies_pass_the_check_that_guards_the_vault(tmp_path: Path) -> None:
    for name, text in (("new", NEW), ("old", OLD), ("copy", work_kind_proof.older_copy(NEW))):
        assert work_kind_proof.validate(_file(tmp_path / f"{name}.yaml", text)) == [], name
    split = NEW + "handover_reasons: []\n"
    assert work_kind_proof.validate(_file(tmp_path / "split.yaml", split)), "two keys that disagree are refused"
