"""The hand-over switch reads the same in each spelling, in each file, by each program that reads it.

The firm's authored proofs are published twice until no seat runs a release that knows only the older name
(``scripts/lib/kind-proofs-publish.sh``), and moved at boot by a script that asks ``shared.work_kind_proofs`` whether
the switch still says the same (``entrypoint-work-kinds.sh``).
"""

from __future__ import annotations

import os
import subprocess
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
SAYS = "handed_reasons=request,no_reply handed_options=whole_email"


def _file(at: Path, text: str) -> Path:
    at.write_text(text, encoding="utf-8")
    return at


@pytest.mark.parametrize("text", [NEW, OLD, work_kind_proof.older_copy(NEW)], ids=["new", "old", "both"])
def test_the_switch_says_the_same_in_either_spelling(tmp_path: Path, text: str) -> None:
    assert work_kind_proofs.switch_said(_file(tmp_path / "p.yaml", text)) == SAYS


@pytest.mark.parametrize(
    ("text", "says"),
    [
        (HEAD, "handed_reasons=None handed_options=None"),
        (HEAD + "handed_reasons: []\n", "handed_reasons= handed_options=None"),
        (HEAD + "handover_reasons: '*'\n", "handed_reasons=* handed_options=None"),
        ("schema: [", "unreadable"),
        (None, "absent"),
    ],
    ids=["none", "off", "all", "broken", "no file"],
)
def test_a_switch_that_is_off_unsaid_or_unreadable_is_told_apart(tmp_path: Path, text: str | None, says: str) -> None:
    """The boot compares these words, so two different settings must never share them."""
    at = tmp_path / "p.yaml"
    if text is not None:
        _file(at, text)
    ran = subprocess.run(  # noqa: S603 - this repo's own module over a temp file
        [sys.executable, "-m", "shared.work_kind_proofs", str(at)],
        env={"PATH": os.environ["PATH"], "PYTHONPATH": ":".join(map(str, ROOTS))},
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert ran.stdout.strip() == says == work_kind_proofs.switch_said(at)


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
