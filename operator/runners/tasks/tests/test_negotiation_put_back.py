"""The firm hears of an offer once, whichever release works the slot: this one, the one before the offer watch asked
about earlier emails (``SEAT``) put back in its place, and this one put forward again over what that one left.

Each slot is worked by that release's own code from its own commit, in its own interpreter (``put_back_seat``), over one
state folder they share. Every name, amount and sentence here is invented.

RETIRE IT with document_deliverables/support/tests/test_negotiation_old_seat.py, once no seat can be put back that far."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest
from negotiation_ws_kit import M1

from tasks import arrivals
from tasks.negotiation import state as state_mod

HERE = Path(__file__).resolve().parent
NEW = HERE.parents[2]
HELPERS = NEW / "document_deliverables/support/tests"
SEAT = "62713583c7ecad45f5274c13e993aa1817eefa04"
FIRST = "c698b8460d77bbbbc8df0e9df86de7cfe3d16ddd"
ROOTS = ("runners/tasks", "runners/tasks/tests", "runners/jobs", "connectors/_sdk", "connectors/_contract", "connectors/smokeball", "")  # fmt: skip
FOLDERS = ("runners", "connectors", "workspace_broker", "contracts", "packs", "bin")
OFFER = "We are authorized to offer $15,000 to resolve all claims. Dana Example."


def _tree(sha: str, into: Path) -> Path:
    """The Operator's code as that commit holds it."""
    argv = ["git", "-C", str(NEW.parent), "archive", sha, *(f"operator/{f}" for f in FOLDERS)]
    got = subprocess.run(argv, capture_output=True, check=False)  # noqa: S603 - a fixed argv over this repo's own pinned commits
    assert got.returncode == 0, f"{sha} is not in this clone: fetch main's full history"
    with tarfile.open(fileobj=io.BytesIO(got.stdout)) as tar:
        tar.extractall(into, filter="data")
    return into / "operator"


@pytest.fixture(scope="module")
def put_back(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The release before the offer watch asked about earlier emails."""
    return _tree(SEAT, tmp_path_factory.mktemp("before"))


@pytest.fixture(scope="module")
def first_to_ask(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The first code that asked, which kept a list and put a yes in ``moves.json`` at once."""
    return _tree(FIRST, tmp_path_factory.mktemp("first"))


class Matter:
    """One matter over its slots: its files, and the state each release leaves the next."""

    def __init__(self, tmp: Path) -> None:
        self.state = tmp / "kept"
        self.files: list[dict[str, Any]] = []
        self.emails = 0
        arrivals.commit("negotiation", M1, [], data=self.state)

    def save(self, fid: str, day: int, words: str = OFFER, name: str = "Offer", sent: int | None = None) -> None:
        self.files.append({"id": fid, "name": name, "words": words, "sent": sent or day, "saved": day})

    def passed(self, fid: str) -> None:
        """An email saved before looks began, and passed over then."""
        self.save(fid, 5, name="CLM-0042")
        row = {"id": fid, "modified": "2026-10-05T18:00:00Z"}
        arrivals.commit("negotiation", M1, [row], data=self.state)

    def stamp(self, fid: str, day: int) -> None:
        next(f for f in self.files if f["id"] == fid)["stamp"] = day

    def slot(self, tree: Path, looked: Any = None, cites: Any = (), date: str = "") -> dict[str, Any]:
        offer = {"cites": list(cites), "date": date} if cites else None
        ask = {"state": str(self.state), "files": self.files, "looked": looked or {}, "offer": offer}
        path = os.pathsep.join([*(str(tree / r) for r in ROOTS), str(HELPERS)])
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"}
        argv = [sys.executable, "-P", str(HERE / "put_back_seat.py")]
        done = subprocess.run(argv, input=json.dumps(ask), env=env, cwd=tree, capture_output=True, text=True, check=False)  # noqa: S603 - this test's own program  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        got = json.loads(done.stdout.splitlines()[-1])
        assert Path(got["at"]).is_relative_to(tree), f"{got['at']} is not {tree}'s own code"
        self.emails += got["said"]["firm"]
        return got["said"]


def _asked(tmp_path: Path) -> Matter:
    """A back yes: an earlier email this release asked about beside a new paper that moves nothing."""
    m = Matter(tmp_path)
    m.passed("b1")
    m.save("n1", 9, "Please call me.")
    assert m.slot(NEW, {"b1": True})["firm"] == 0
    return m


def test_an_offer_the_release_before_cannot_enter_reaches_the_firm_over_a_back_yes(tmp_path: Path, put_back: Path) -> None:  # fmt: skip
    """FALSIFIER: keep the yes where the release before looks for what the firm has heard of."""
    m = _asked(tmp_path)
    m.save("o1", 15)
    got = m.slot(put_back, {}, ["o1", "b1"], "2026-10-15")
    assert (got["new"], m.emails) == (["o1"], 1)


def test_put_back_then_forward_the_same_offer_on_another_day_is_not_told_again(tmp_path: Path, put_back: Path) -> None:
    """Variation: forward again, the yes is still one of the matter's papers, and the later paper gives an earlier day."""
    m = _asked(tmp_path)
    m.save("o1", 15)
    m.slot(put_back, {}, ["o1", "b1"], "2026-10-15")
    m.save("o2", 17, sent=12)
    got = m.slot(NEW, {}, ["o2", "o1", "b1"], "2026-10-12")
    assert {"b1", "o1", "o2"} <= set(got["shown"]) and m.emails == 1


def test_a_back_yes_the_release_before_told_of_is_told_once_more_when_forward_again_and_no_more(tmp_path: Path, put_back: Path) -> None:  # fmt: skip
    """Variation: stamped again while the release before is in place, it is looked at, then read, by that one. Its hold
    names no payer, so it does not prove which offer the firm heard of: one email more, and this release's hold does."""
    m = _asked(tmp_path)
    m.stamp("b1", 16)
    assert m.slot(put_back, {"b1": True})["new"] == []
    got = m.slot(put_back, {}, ["b1"], "2026-10-05")
    assert (got["new"], m.emails) == (["b1"], 1)
    for fid, day in (("o2", 18), ("o3", 12)):
        m.save(fid, 18, sent=day)
        assert "b1" in m.slot(NEW, {}, [fid, "b1"], f"2026-10-{day}")["shown"]
        assert m.emails == 2


def test_a_reading_by_the_release_before_that_told_the_firm_nothing_proves_nothing(tmp_path: Path, put_back: Path) -> None:  # fmt: skip
    """It cannot say here that it read the email, so the firm is told. FALSIFIER: infer it from ``moves.json``."""
    m = _asked(tmp_path)
    m.stamp("b1", 16)
    m.slot(put_back, {"b1": True})
    assert (m.slot(put_back)["new"], m.emails) == (["b1"], 0)
    m.save("o2", 18)
    m.slot(NEW, {}, ["o2", "b1"], "2026-10-18")
    assert m.emails == 1


def test_a_back_yes_read_as_new_here_is_heard_of_by_the_release_before(tmp_path: Path, put_back: Path) -> None:
    """Variation, the other way about. FALSIFIER: say only in the newer record that a run read it."""
    m = _asked(tmp_path)
    m.stamp("b1", 16)
    got = m.slot(NEW, {}, ["b1"], "2026-10-05")
    assert (got["new"], m.emails) == (["b1"], 1)
    m.save("o2", 18)
    got = m.slot(put_back, {}, ["o2", "b1"], "2026-10-18")
    assert "b1" in got["shown"] and m.emails == 1


def test_what_the_first_release_to_ask_left_is_set_right_at_the_next_slot(tmp_path: Path, put_back: Path) -> None:
    """It kept the yes in ``moves.json`` too. One slot of this release, and the one before can be put back."""
    m = _asked(tmp_path)
    state_mod.dump(m.state / state_mod.ASKED_BACK, {M1: ["b1"]})
    state_mod.dump(m.state / state_mod.MOVES, {state_mod.SINCE: "2026-10-20", M1: ["b1"]})
    m.save("n2", 11, "Thank you.")
    assert "b1" in m.slot(NEW)["shown"]
    m.save("o1", 15)
    m.slot(put_back, {}, ["o1", "b1"], "2026-10-15")
    assert m.emails == 1


@pytest.mark.parametrize("stamped", [False, True], ids=["cited by a new paper", "stamped again and read"])
def test_what_the_first_release_to_ask_told_of_a_back_yes_is_told_once_more_and_no_more(tmp_path: Path, first_to_ask: Path, stamped: bool) -> None:  # fmt: skip
    """Variation: its hold names no payer, as above. Two later papers, each on a day of its own, cite the yes alone."""
    m = Matter(tmp_path)
    m.passed("b1")
    m.save("n1", 9, "Please call me.")
    m.slot(first_to_ask, {"b1": True})
    if stamped:
        m.stamp("b1", 16)
        m.slot(first_to_ask, {}, ["b1"], "2026-10-05")
    else:
        m.save("o1", 15)
        m.slot(first_to_ask, {}, ["o1", "b1"], "2026-10-15")
    assert m.emails == 1
    for fid, day in (("o2", 17), ("o3", 12)):
        m.save(fid, 18, sent=day)
        assert fid in m.slot(NEW, {}, [fid, "b1"], f"2026-10-{day}")["new"]
        assert m.emails == 2
