"""A slot planned by the seat's release before the offer watch asked about earlier emails is worked by this workspace
exactly as the workspace before this change worked it, and that seat enters the same rows from either's record.

The workspace goes live at its merge and a seat is released later, so the next slots come from the older seat. Each
side here is that version's own code from its own commit, in its own interpreter, at $0: the plans are what the seat's
release prints over its own made-up seat (old_seat_seat.py), and each workspace lays one out, asks the same supplied
model and delivers (old_seat_workspace.py). Compared, byte for byte: each look and each read, its key, its order and
its whole request; the record sent; and what the older seat then plans, writes and tells. ``-s`` prints them side by side.

RETIRE IT, with its two programs, once no seat runs a release as old as ``SEAT``: it pins what that seat gets, so a later
change meant for every seat (a new brief) has no reason to keep it."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.negotiation import sift

HERE = Path(__file__).resolve().parent
NEW = HERE.parents[2]
#: The seat's release on 2026-12-31, and the workspace then live beside it (main before this change).
SEAT = "62713583c7ecad45f5274c13e993aa1817eefa04"
TODAY = "168239f858b34f7ff90ff7ac64124317f6b38578"
FOLDERS = ("document_deliverables", "packs", "runners", "connectors", "workspace_broker", "shared", "contracts", "bin")
ROOTS = ("runners/tasks", "runners/tasks/tests", "runners/jobs", "connectors/_sdk", "connectors/_contract", "connectors/smokeball", "")  # fmt: skip
CAP = 10_000_000


def _tree(sha: str, into: Path) -> Path:
    """The Operator's code as the commit holds it."""
    repo = NEW.parent
    have = subprocess.run(["git", "-C", repo, "ls-tree", "--name-only", sha, "operator/"], capture_output=True, text=True, check=False)  # noqa: S603 - a pinned commit of this repo  # fmt: skip
    assert have.returncode == 0, f"{sha} is not in this clone: fetch main's full history"
    paths = [p for p in have.stdout.split() if p.removeprefix("operator/") in FOLDERS]
    got = subprocess.run(["git", "-C", repo, "archive", sha, *paths], capture_output=True, check=True)  # noqa: S603 - a fixed argv over this repo's own pinned commits
    with tarfile.open(fileobj=io.BytesIO(got.stdout)) as tar:
        tar.extractall(into, filter="data")
    return into / "operator"


def _in(tree: Path, program: str, ask: dict[str, Any]) -> Any:
    """What ``program`` says over ``tree``'s own code, in its own interpreter."""
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(str(tree / r) for r in ROOTS), "PYTHONDONTWRITEBYTECODE": "1"}  # fmt: skip
    done = subprocess.run([sys.executable, "-P", str(HERE / program)], input=json.dumps(ask), env=env, cwd=tree, capture_output=True, text=True, check=False)  # noqa: S603 - this test's own program  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    said = json.loads(done.stdout.splitlines()[-1])
    at = said["at"] if isinstance(said["at"], list) else [said["at"]]
    assert all(Path(p).is_relative_to(tree) for p in at), f"{at} is not {tree}'s own code"
    return said


class Sides:
    """The older seat, and both workspaces over its plans."""

    def __init__(self, tmp: Path) -> None:
        self.seat_tree = _tree(SEAT, tmp / "seat")
        self.trees = {"today": _tree(TODAY, tmp / "today"), "branch": NEW}
        self.slots = _in(self.seat_tree, "old_seat_seat.py", {"act": "plan"})["said"]

    def work(self, side: str, slot: str, **ask: Any) -> Any:
        return _in(self.trees[side], "old_seat_workspace.py", {"cap": CAP, **self.slots[slot], **ask})

    def both(self, slot: str, **ask: Any) -> dict[str, Any]:
        return {side: self.work(side, slot, **ask) for side in self.trees}

    def enter(self, slot: str, records: dict[str, Any]) -> dict[str, Any]:
        ask = {"act": "enter", "slot": slot, "plan": self.slots[slot]["plan"], "records": records}
        return _in(self.seat_tree, "old_seat_seat.py", ask)["said"]


@pytest.fixture(scope="module")
def sides(tmp_path_factory: pytest.TempPathFactory) -> Sides:
    return Sides(tmp_path_factory.mktemp("versions"))


# -- side by side ------------------------------------------------------------------------------------------------------


def _print(what: str, today: Any, branch: Any) -> None:
    a, b = (json.dumps(x, sort_keys=True, ensure_ascii=False) for x in (today, branch))
    print(f"  {what}  [{'SAME' if a == b else 'DIFFERENT'}]\n    today : {a}\n    branch: {b}")


def _call(call: list[Any]) -> dict[str, Any]:
    """A call as it is printed: its key, its whole request by size and sha256, and what each block holds, in order."""
    key, request = call
    said = json.dumps(request, ensure_ascii=False)
    blocks = []
    for block in request["messages"][0]["content"]:
        name, _nl, text = block["text"].partition("\n")
        holds = name.removeprefix("=== inputs/").removesuffix(" ===")
        if holds == "emails.json":
            holds += " " + " | ".join(e["email"].split("\n\n", 1)[1][:36].strip() for e in json.loads(text))
        blocks.append(f"{holds} {len(text)}c {hashlib.sha256(text.encode()).hexdigest()[:12]}")
    return {"key": key, "chars": len(said), "sha256": hashlib.sha256(said.encode()).hexdigest(), "blocks": blocks}


def _same(title: str, said: dict[str, Any]) -> dict[str, Any]:
    """Both sides printed beside each other, then held to be the same; the run, as either gave it."""
    today, branch = said["today"], said["branch"]
    print(f"\n== {title}")
    _print("how it ended", today["ended"], branch["ended"])
    for n in range(max(len(today["calls"]), len(branch["calls"]))):
        _print(f"model call {n + 1}", *(_call(s["calls"][n]) if n < len(s["calls"]) else None for s in (today, branch)))
    for key in dict.fromkeys([*today.get("record", {}), *branch.get("record", {})]):
        _print(f"record: {key}", *(s["record"].get(key, "(absent)") for s in (today, branch)))
    for step, was in today["results"].items():  # what the workspace keeps for itself between its steps
        now = branch["results"][step]
        assert {k: now.get(k) for k in was} == was
        print(
            f"  kept by '{step}' for the next step, on the branch alone: { {k: v for k, v in now.items() if k not in was} }"
        )
    assert today["ended"] == branch["ended"]
    assert json.dumps(today["calls"]) == json.dumps(branch["calls"])  # text, so an order is a difference too
    assert json.dumps(today.get("record")) == json.dumps(branch.get("record"))
    return today


def _entered(sides: Sides, slot: str, said: dict[str, Any]) -> dict[str, Any]:
    """The older seat's own writer given each record."""
    got = sides.enter(slot, {side: each["record"] for side, each in said.items()})
    for key in got["today"]:
        _print(f"the older seat, {key}", got["today"][key], got["branch"][key])
    assert json.dumps(got["today"]) == json.dumps(got["branch"])
    assert got["today"]["exit"] == 0
    return got["today"]


def _keys(run: dict[str, Any]) -> list[str]:
    return [k for k, _q in run["calls"]]


def _costs(sides: Sides, slot: str) -> list[int]:
    return sides.work("today", slot, caps=[])["costs"]


def _look_cost(email: dict[str, Any]) -> int:
    return sift.cost([email])


# -- the slots ---------------------------------------------------------------------------------------------------------


def test_the_older_seats_plan_says_nothing_of_earlier_emails(sides: Sides) -> None:
    """What makes it the older shape, by its own print."""
    for slot in sides.slots.values():
        assert "emails" in slot["plan"] and not {"back", "look_left_micros"} & set(slot["plan"])


def test_an_offer_and_plain_emails_looked_yes_no_and_silent(sides: Sides) -> None:
    said = sides.both("mixed")
    run = _same("an offer paper and seven plain emails: yes, no, no answer", said)
    assert _keys(run) == ["look:1", "read:1:1", "read:2:1"]
    assert set(run["record"]["looked"].values()) == {True, False, None} and "look_micros" not in run["record"]
    got = _entered(sides, "mixed", said)
    assert len(got["writes"]) == 1 and len(got["notices"]) == 1


@pytest.mark.parametrize("dead", [["look:2"], ["look:1", "look:2"]], ids=["second", "both"])
def test_emails_of_two_calls_one_or_both_never_answered(sides: Sides, dead: list[str]) -> None:
    said = sides.both("two_calls", dead=dead)
    run = _same(f"two matters and 26 plain emails; no answer to {' and '.join(dead)}", said)
    assert _keys(run) == ["look:1", "look:2", "read:1:1", "read:2:1", "read:1:2", "read:2:2"]
    assert len(_entered(sides, "two_calls", said)["writes"]) == 2


def test_two_matters_one_over_the_money_and_left_for_later(sides: Sides) -> None:
    first, second = _costs(sides, "over_the_money")
    said = sides.both("over_the_money", cap=first + second // 50)
    run = _same("two matters, the second past the money", said)
    assert [("later" in d) for d in run["record"]["documents"]] == [False, True]
    assert 0 < len(run["record"]["looked"]) < 6  # and the looks stop where what is left does
    assert len(_entered(sides, "over_the_money", said)["writes"]) == 1


def test_a_matter_with_earlier_papers_one_riding_for_when_it_was_saved(sides: Sides) -> None:
    said = sides.both("earlier")
    run = _same("a matter with an earlier offer and an email saved near the new one", said)
    ids = [e["file_id"] for e in run["results"]["documents"]["batches"][0]["index"]]
    assert ids == ["offer-915260", "earlier-offer", "near-email"]
    assert len(_entered(sides, "earlier", said)["writes"]) == 1


def test_a_plan_with_no_emails_to_look_at(sides: Sides) -> None:
    said = sides.both("no_emails")
    run = _same("two offer papers and no other email", said)
    assert _keys(run)[0] == "read:1:1" and "looked" not in run["record"]
    assert len(_entered(sides, "no_emails", said)["writes"]) == 2


def test_a_plan_with_only_emails(sides: Sides) -> None:
    said = sides.both("only_emails")
    run = _same("no offer paper, four plain emails", said)
    assert _keys(run) == ["look:1"] and run["record"]["documents"] == []
    assert _entered(sides, "only_emails", said)["writes"] == []


def test_a_matter_whose_readers_answer_no_lists(sides: Sides) -> None:
    bad = sides.slots["no_emails"]["plan"]["documents"][0]["matter_id"]
    said = sides.both("no_emails", bad=[bad])
    run = _same("two matters, the first's readers answer no lists", said)
    assert "read:1:1:again" in _keys(run) and "failed" in run["record"]["documents"][0]
    assert len(_entered(sides, "no_emails", said)["writes"]) == 1


# -- a run taken up again ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", range(1, 6))
def test_a_run_taken_up_again_by_either_version_ends_as_the_one_never_stopped(sides: Sides, tmp_path: Path, at: int) -> None:  # fmt: skip
    """The last is the slot the merge itself lands in: paused on the workspace before, taken up by this one."""
    whole = sides.work("today", "two_calls")
    said = {}
    for name, starts, ends in (("today", "today", "today"), ("branch", "branch", "branch"), ("across", "today", "branch")):  # fmt: skip
        held = str(tmp_path / name)
        paused = sides.work(starts, "two_calls", pause=at, held=held)
        assert paused["ended"] == "paused" and len(paused["calls"]) == at
        said[name] = sides.work(ends, "two_calls", held=held)
    _same(f"paused after call {at}, taken up by the same version", said)
    run = _same(f"paused after call {at} by today's, taken up by the branch's", {**said, "branch": said["across"]})
    assert json.dumps([run["calls"], run["record"]]) == json.dumps([whole["calls"], whole["record"]])


# -- the money's edges -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slot", ["three_matters", "over_the_money", "two_calls"])
def test_at_every_edge_of_the_money_the_same_emails_are_asked_and_the_same_matters_wait(sides: Sides, slot: str) -> None:  # fmt: skip
    """Every cap to the micro around where each matter, then each email, stops fitting. FALSIFIER: round what the reads
    cost matter by matter and not once, and at some of these caps one email more, or fewer, is asked about."""
    costs = _costs(sides, slot)
    whole = sum(costs)
    emails = sides.slots[slot]["plan"]["emails"]
    edges = {sum(costs[:n]) for n in range(1, len(costs) + 1)}
    edges |= {whole + sum(_look_cost(e) for e in emails[:n]) for n in range(1, len(emails) + 1)}
    caps = sorted({max(e + d, 1) for e in edges for d in range(-5, 6)})
    said = {side: sides.work(side, slot, caps=caps)["caps"] for side in sides.trees}
    differ = [(c, a, b) for c, a, b in zip(caps, said["today"], said["branch"], strict=True) if a != b]
    print(f"\n== {slot}: {len(caps)} caps from ${caps[0] / 1e6:.6f} to ${caps[-1] / 1e6:.6f}, {len(differ)} planned differently")  # fmt: skip
    for cap, a, b in differ[:10]:
        _print(f"cap {cap} micros", a, b)
    assert differ == []
    assert len({len(a[0]) for a in said["today"] if len(a) == 3}) > len(emails) // 2  # the edges are really crossed
