"""One matter or conversation is worked by one route at a time: a pass behind the older route's rows, and those rows
behind a pass. The claims are the older route's own, made by its own command. All invented."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from control.tests.workspace_world import Workspace, lay, ready
from control.workspace import home
from control.workspace.older import Older, key

CLAIM = Path(__file__).resolve().parents[2] / "ops-machine" / "bin" / "ops-finisher-claim"
ROW, OTHER = "01HHHHHHHHHHHHHHHHHHHHHHHH", "01HTTTTTTTTTTTTTTTTTTTTTTT"
NUMBER = "2031-0042"


class Row:
    """What the seat says of the older route's rows and of a matter."""

    def __init__(self) -> None:
        self.ours, self.asked = True, list[str]()

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if op == "matter_record":
            return {"ok": True, "record": {"matter_number": NUMBER}}
        return (
            {"ok": True, "row": {"id": args["owed_id"]}} if self.ours else {"ok": False, "error": "already_delivered"}
        )


class Both:
    """A workspace with both routes on it."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.w, self.row = tmp, Workspace(tmp, lay(), ready()), Row()
        self.w.root = tmp / "workrunner" / "control"
        self.w.lead.root = self.w.root
        self.claims = tmp / "finisher" / "claims"
        object.__setattr__(self.w.setup, "root", self.w.root)
        object.__setattr__(self.w.setup, "older", Older(self.claims, self.row))

    def old(self, *args: str, now: int = 1_000_000) -> list[str]:
        env = {
            "PATH": os.environ["PATH"], "HOME": str(self.tmp), "OPS_FINISHER_NOW": str(now),
            "OPS_FINISHER_FREE_MB": "99999", "OPS_FINISHER_BOOT_ID": "boot-a", "OPS_FINISHER_LAUNCH": "true",
        }  # fmt: skip
        done = subprocess.run([str(CLAIM), *args], env=env, capture_output=True, text=True, check=True)  # noqa: S603 - our own script, fixed arguments
        return done.stdout.split()

    def start(self, row: str, *keys: str) -> list[str]:
        return self.old("start", row, "as_asked", "workrunner", ",".join(keys) or "-")


@pytest.fixture
def both(tmp_path: Path) -> Both:
    if not shutil.which("jq"):
        pytest.skip("the claims are read with jq")
    return Both(tmp_path)


def test_the_keys_are_the_candidates_own(both: Both) -> None:
    sys.path.insert(0, str(CLAIM.parents[1] / "finisher"))
    try:
        import candidates  # pyright: ignore[reportMissingImports]
    finally:
        sys.path.pop(0)
    theirs = candidates.claim_keys({"matter_number": NUMBER, "conversation_id": "c-1"})
    assert theirs.split(",") == [key("m", NUMBER), key("t", "c-1")]


@pytest.mark.parametrize("shares", ["matter", "thread"])
def test_a_pass_waits_while_an_older_row_shares_its_matter_or_thread(both: Both, shares: str) -> None:
    one = both.w.firm.email("m-1")
    conversation = both.w.firm.mail.messages[0].conversation_id
    on = key("m", NUMBER) if shares == "matter" else key("t", conversation)
    assert both.start(ROW, on)[0] == "STARTED"
    both.w.tick(4)
    p = both.w.at(one)
    # The thread is known at once; the matter only when the Lead has settled it.
    assert (p.step, len(both.w.lead.told)) == (home.LEAD, 1 if shares == "matter" else 0)
    assert p["behind"] == ROW and not p.get("cannot")
    both.old("end", ROW, "1", "done", "to_monitor")  # its own lead does the work now: it is still at work
    both.w.tick(2)
    assert both.w.at(one)["behind"] == ROW
    both.row.ours = False
    both.w.tick(6)
    assert both.w.firm.state(one) == "closed"
    assert both.row.asked.count("matter_record") == 1


@pytest.mark.parametrize("end", [("asked", "asked_firm:example_needed"), ("done", "delivered"), ("held", "expired")])
def test_a_row_not_at_work_here_holds_no_pass(both: Both, end: tuple[str, str]) -> None:
    one = both.w.firm.email("m-1")
    both.start(ROW, key("m", NUMBER))
    both.old("end", ROW, "1", *end)
    both.w.tick(6)
    assert both.w.firm.state(one) == "closed"


def test_a_row_waits_only_while_a_pass_at_work_shares_its_matter_or_thread(both: Both) -> None:
    folder = both.w.root / "passes"
    folder.mkdir(parents=True)

    def at(step: str, **more: Any) -> None:
        (folder / "R-1.json").write_text(json.dumps({"step": step, "keys": [key("m", NUMBER)], **more}))

    for step in home.AT_WORK:
        at(step)
        assert both.start(ROW, key("m", NUMBER), key("t", "c-9")) == ["WAIT", ROW, "control", "R-1"]
    assert both.start(OTHER, key("m", "another"))[0] == "STARTED"
    assert not list(both.claims.glob(f"{ROW}*"))  # nothing was claimed for the one that waited
    at(home.HELD)
    assert both.start(ROW, key("m", NUMBER))[0] == "STARTED"


def test_a_row_does_not_wait_for_the_pass_that_waits_for_it(both: Both) -> None:
    both.start(ROW, key("m", NUMBER))
    both.old("end", ROW, "1", "continue", "continue:a.1")
    folder = both.w.root / "passes"
    folder.mkdir(parents=True)
    (folder / "R-1.json").write_text(json.dumps({"step": home.LEAD, "keys": [key("m", NUMBER)], "behind": ROW}))
    assert both.start(ROW, key("m", NUMBER))[0] == "STARTED"
