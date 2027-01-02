"""Work already under way when the firm's workspace and its seat are on different releases.

The two are released on their own, so for a while each release one of them is a version ahead, and a roll back puts
the seat behind again. An offer slot and an emailed request are begun on one pair of versions, cut off in the middle
of their one write and their one reply (or before the reply), finished on the next pair and asked once more on a third. Whatever the
pairs, the offer is entered once, the firm is told of it once, and the request is answered once.

Each side is its version's own code: the seat's start-up (the folder move of ``entrypoint-work-kinds.sh``, the image's
links, its tables), its runner and its broker; the workspace's seat calls. Only the network, Smokeball and the
mailbox are made up (``workspace_cross_version_seat.py``).

A seat may also swap its tasks bundle alone, on the image it has: then its runner is the new version's, and its Broker,
its start-up and its folders the old one's (``new_bundle_on_old_image``).

The old version is the tree ``$TASKS_CROSS_VERSION_AS_RELEASED`` names (``bin/goldens/cross-version-hosts.py``);
unset, both are this tree and one case checks the instrument."""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from bin.lib import seat_names
from negotiation_ws_kit import both, event

OLD_ENV = "TASKS_CROSS_VERSION_AS_RELEASED"
TESTS = Path(__file__).resolve().parent
NEW = TESTS.parents[2]
OLD = Path(os.environ.get(OLD_ENV) or NEW)
ROOTS = ("runners/tasks", "runners/tasks/tests", "connectors/_sdk", "connectors/_contract",
         "connectors/smokeball", "hermes-smd-overlay", "")  # fmt: skip
#: What a tasks bundle brings a seat: the runner's wheel, with what it takes from the two folders beside it, and ours that
#: it is installed with. Everything else of ``ROOTS`` comes with the seat's image.
BUNDLE = ("runners/tasks", "runners/tasks/tests", "runners/tasks/beside", "connectors/_sdk", "connectors/_contract",
          "connectors/smokeball")  # fmt: skip
SEAT = TESTS / "workspace_cross_version_seat.py"

#: The volume block of a version's entrypoint, as written, under a test root; a bind mount is a link here.
BOOT = r"""
set -e
log() { echo "$*"; }; install() { mkdir -p "${@: -1}"; }; mountpoint() { false; }
mount() { rmdir "$3"; ln -s "$2" "$3"; }
rm -rf "$1/run"; mkdir -p "$1/run"
. "$2/_seat-layout.generated.sh"
SMD_AUTHORED_KINDS=negotiation SMD_TASKS_VOLUME_ROOT="$1" TASKS_DATA_DIR=unset
SMD_AUTHORED_LANES=$SMD_AUTHORED_KINDS SMD_JOBS_VOLUME_ROOT="$1" JOBS_DATA_DIR=unset  # the old names, for main's seat
eval "$(sed -nE '/^# >>> (jobs|tasks)-volume/,/^# <<< (jobs|tasks)-volume/p' "$2/entrypoint-work-kinds.sh")"
mkdir -p "$1${SMD_LAYOUT_NEGOTIATION_QUEUE}" "$1/opt/data/audit"; ln -s "$1/opt/data/audit" "$1${SMD_LAYOUT_AUDIT_RUN}"
"""
#: A module of the workspace's code by the first of its names that version has: today's, then each from before.
THERE = """
import importlib
def there(*names):
    for name in names:
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if not name.startswith(str(exc.name)):
                raise
    raise ModuleNotFoundError(names)
"""
#: One seat call by the workspace's code. Its waits for a restarting seat are not what is checked.
CALL = (
    THERE
    + """
import json, sys, time
from pathlib import Path
time.sleep = lambda s: None
which, repo, op, args = sys.argv[1:]
args = json.loads(args)
say = lambda line: print(line, file=sys.stderr)
if which == "adapter":
    print(json.dumps(there("document_deliverables.seat.calls.seat_calls", "document_deliverables.support.seat_calls",
                           "workrunner_adapters.seat_calls").RealSeat("hermes-example", Path(repo), log=say)(op, args)))
else:
    print(json.dumps(there("document_deliverables.seat.door", "document_deliverables.plumbing.seat",
                           "eight.plumbing.seat").RealSeat("hermes-example", Path(repo), log=say).call(op, **args)))
"""
)


#: Whether a version's workspace calls the task it asks its seat about a job, asked of that version's own code.
SAYS_JOB = (
    THERE
    + """
import inspect
seat_calls = there("document_deliverables.seat.calls.seat_calls", "document_deliverables.support.seat_calls",
                   "workrunner_adapters.seat_calls")
print("job" in inspect.signature(seat_calls.RealSeat.op_negotiation_take).parameters)
"""
)
#: Whether a version's seat has a word of its own for a reply that may or may not have gone.
SAYS_UNKNOWN = """
from workspace_broker import bound_replies
print(hasattr(bound_replies, "asked_again"))
"""


def _path(tree: Path) -> str:
    return os.pathsep.join(str(tree / r) for r in ROOTS)


def _seat_path(image: Path, bundle: Path) -> str:
    """Where a seat's tasks python finds our code, its bundle first."""
    if image == bundle:
        return _path(image)
    return os.pathsep.join([*(str(bundle / r) for r in BUNDLE), *(str(image / r) for r in ROOTS if r not in BUNDLE)])


@functools.cache
def _asks(tree: Path, program: str) -> bool:
    """What a version says of itself: the one before has a name or a word until the release that changed it is that one."""
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": _path(tree)}  # and -P: never the tree this is run from
    done = subprocess.run([sys.executable, "-P", "-c", program], env=env, capture_output=True, text=True, check=True)  # noqa: S603 - this test's own command
    return done.stdout.strip() == "True"


class Pair:
    """A workspace and a seat, each on a version that can change between two calls."""

    def __init__(self, root: Path) -> None:
        self.root, self.workspace, self.seat = root, NEW, NEW
        (root / "opt/data").mkdir(parents=True)
        (root / "tmp").mkdir()
        fly = root / "bin/fly"
        fly.parent.mkdir()
        fly.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -P {shlex.quote(str(SEAT))} "$@"\n')
        fly.chmod(0o755)

    def _env(self, tree: Path) -> dict[str, str]:
        path = f"{self.root / 'bin'}:{os.environ['PATH']}"
        return {"PATH": path, "PYTHONPATH": _path(tree), "XV_ROOT": str(self.root), "HOME": str(self.root)}

    def _run(self, argv: list[str], tree: Path) -> str:
        done = subprocess.run(argv, env=self._env(tree), cwd=self.root, capture_output=True, text=True, check=False)  # noqa: S603 - this test's own commands
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-4000:]
        return done.stdout

    def now(self, workspace: Path, seat: Path, bundle: Path | None = None) -> None:
        """The workspace on one version and the seat started on another, over the same volume; its tasks ``bundle`` is its
        image's own unless named."""
        self.workspace, self.seat = workspace, seat
        templates = seat / "templates"
        said = self._run(["bash", "-c", BOOT, "boot", str(self.root), str(templates)], seat)
        assert "REFUSED" not in said, said
        # The image's own folder for the runner and, on the version before, its link, from the version's Dockerfile.
        found = re.search(
            r"^RUN install .*/opt/(\w+) /opt/connectors/smokeball(?: && ln -s (\w+) (/opt/\w+))?$",
            (templates / "Dockerfile").read_text(),
            re.M,
        )
        assert found and found[2] in (None, found[1])
        for old in ("tasks", "jobs"):
            self._run(["rm", "-rf", f"{self.root}/opt/{old}"], seat)
        python = self.root / "opt" / found[1] / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\nexport PYTHONPATH={shlex.quote(_seat_path(seat, bundle or seat))}\n'
                          f'exec {shlex.quote(sys.executable)} -P {shlex.quote(str(SEAT))} python "$@"\n')  # fmt: skip
        python.chmod(0o755)
        if found[2]:
            (self.root / found[3].lstrip("/")).symlink_to(found[2])
        if (seat / "workspace_broker/task_tables.py").is_file():  # the version before settles its tables at its boot
            db = f"{self.root}/opt/data/audit/audit.db"
            self._run([sys.executable, "-m", "workspace_broker.task_tables", db], seat)
        self.python = python

    def on_seat(self, *argv: str) -> Any:
        out = self._run([str(self.python), *argv], self.seat)
        return json.loads(out) if out.strip() else None

    def _call(self, which: str, op: str, args: dict[str, Any]) -> dict[str, Any]:
        before = which == "adapter" and _asks(self.workspace, SAYS_JOB)
        if before and "task" in args:
            args = {("job" if key == "task" else key): value for key, value in args.items()}
        argv = [sys.executable, "-c", CALL, which, str(self.workspace.parent), op, json.dumps(args)]
        got = json.loads(self._run(argv, self.workspace).splitlines()[-1])
        print(op, got)
        return (
            seat_names.known_fields({("task" if key == "job" else key): v for key, v in got.items()}) if before else got
        )

    def ask(self, op: str, **args: Any) -> dict[str, Any]:
        return self._call("adapter", op, args)

    def request(self, op: str, **args: Any) -> dict[str, Any]:
        return self._call("eight", op, args)


#: What happens to the pair (the workspace's version, the seat's) while the work is under way.
CASES = {
    "new_workspace_old_seat": [(NEW, OLD), (NEW, OLD), (NEW, OLD)],
    "old_workspace_new_seat": [(OLD, NEW), (OLD, NEW), (OLD, NEW)],
    "release_workspace_first": [(OLD, OLD), (NEW, OLD), (NEW, NEW)],
    "release_seat_first": [(OLD, OLD), (OLD, NEW), (NEW, NEW)],
    "roll_back_seat_first": [(NEW, NEW), (NEW, OLD), (OLD, OLD)],
    "roll_back_workspace_first": [(NEW, NEW), (OLD, NEW), (OLD, OLD)],
    "new_bundle_on_old_image": [(NEW, OLD), (NEW, OLD, NEW), (NEW, OLD, NEW)],
}


def _record(slot: str, plan: dict[str, Any]) -> dict[str, Any]:
    said = "We are authorized to offer $15,000 to resolve all claims."
    [doc] = plan["documents"]
    offer = event([(doc["file_id"], 0)], said, "offer", 15000, "2026-10-05")
    return {
        "job": slot,
        "asks": plan["asks"],
        "seen": plan["seen"],
        "cents": 120,
        "documents": [{"file_id": doc["file_id"], "sha256": doc["sha256"]}],
        "matters": [{"matter": doc["matter_id"], "reads": both(offer)}],
    }


@pytest.mark.parametrize("reply_lost", [False, True], ids=["reply_waiting", "reply_lost"])
@pytest.mark.parametrize("case", list(CASES) if os.environ.get(OLD_ENV) else ["release_workspace_first"])
def test_work_under_way_is_finished_once(tmp_path: Path, case: str, reply_lost: bool) -> None:
    """MUTATION: drop either link, either set of views or either name's move from one version and this fails."""
    begun, finished, asked_again = CASES[case]
    pair = Pair(tmp_path)

    pair.now(*begun)
    ids = pair.on_seat("seed")
    slot, owed = ids["slot"], ids["owed"]
    assert pair.ask("negotiation_envelope", task=slot)["ok"]
    assert pair.ask("negotiation_take", task=slot)["ok"]
    plan = pair.ask("negotiation_plan", task=slot)
    assert [d["file_id"] for d in plan["documents"]] == ["f1"], plan
    record = _record(slot, plan)
    dry = pair.ask("negotiation_enter", task=slot, record=record, confirm=None)
    assert dry["ok"], dry
    entry = {"task": slot, "record": record, "confirm": dry["digest"], "plan": dry["plan"]}
    assert pair.request("handover_row", owed_id=owed)["row"]["id"] == owed
    reply = {"record": {"owed_id": owed, "form": "answer", "files": [], "message": "The opposition is due March 3."}}
    pair.on_seat("break")
    assert not pair.ask("negotiation_enter", **entry)["ok"]
    if reply_lost:  # it went, and its answer never came: from here it is never sent again
        # A release from before the seat had a word for it says ``failed``; this tree, and any release since, ``unknown``.
        said = "unknown" if pair.seat == NEW or _asks(pair.seat, SAYS_UNKNOWN) else "failed"
        assert pair.request("handover_deliver", **reply)["reply"] == said
    else:
        assert pair.request("handover_stage", owed_id=owed)["staged"]

    pair.now(*finished)
    pair.on_seat("mend")
    assert pair.ask("negotiation_state", task=slot)["state"] == "running"
    assert pair.ask("negotiation_envelope", task=slot)["ok"]
    assert pair.on_seat("states") == [[slot, "running"]]
    assert pair.ask("negotiation_enter", **entry)["ok"]
    assert (pair.request("handover_deliver", **reply)["reply"] == "sent") is not reply_lost

    pair.now(*asked_again)
    assert pair.ask("negotiation_state", task=slot)["state"] == "delivered"
    assert pair.ask("negotiation_enter", **entry) == {"ok": True, "error": "already_delivered"}
    assert pair.request("handover_deliver", **reply)["reply"] != "sent"
    seen = pair.on_seat("seen", slot)
    assert (seen["rows"], seen["notices"], seen["replies"]) == (1, 1, 1), seen


@pytest.mark.parametrize("case", list(CASES) if os.environ.get(OLD_ENV) else ["release_workspace_first"])
def test_every_other_kind_is_held_given_back_and_ended(tmp_path: Path, case: str) -> None:
    """A chronology and a litigation list, each taken on one pair, given back on the next, and taken again and ended
    on a third: one row each, in the state the workspace left it. A demand, which no workspace takes, is read by each
    pair and stays as it was submitted."""
    begun, carried_on, ended = CASES[case]
    pair = Pair(tmp_path)

    def states() -> dict[str, str]:
        rows = pair.on_seat("states")
        assert len(rows) == len(kinds) + 1, rows
        assert pair.ask("demand_envelope", task=demand)["task"]["task_id"] == demand
        held = dict(rows)
        assert held.pop(demand) == "submitted"
        return held

    pair.now(*begun)
    kinds = pair.on_seat("seed_kinds")
    demand = kinds.pop("demand")
    pair.now(*begun)  # a table made since the last start is under its other name from the next one
    waiting = states()
    for op, task in kinds.items():
        assert pair.ask(f"{op}_take", task=task)["ok"]
        assert pair.ask(f"{op}_progress", task=task, marker="reading", cents=40)["ok"]

    pair.now(*carried_on)
    assert set(states().values()) == {"running"}
    for op, task in kinds.items():
        assert pair.ask(f"{op}_envelope", task=task)["task"]["task_id"] == task
        assert pair.ask(f"{op}_release", task=task)["ok"]
    assert states() == waiting

    pair.now(*ended)
    for op, task in kinds.items():
        assert pair.ask(f"{op}_take", task=task)["ok"]
        assert pair.ask(f"{op}_end", task=task, code="no_capacity", cents=60)["ok"]
        assert not pair.ask(f"{op}_take", task=task)["ok"]
    assert set(states().values()) == {"failed"}


@pytest.mark.parametrize("case", list(CASES) if os.environ.get(OLD_ENV) else ["release_workspace_first"])
def test_what_the_workspace_reports_is_kept_and_a_stop_is_handed_back(tmp_path: Path, case: str) -> None:
    """The two verbs whose records hold a field with a name before: what a request's runs cost (``work_kind``, and the
    whole report is lost when one run's cannot be read), and a stopped task (``task_id``). Each pair keeps both.

    MUTATION: take ``task_id`` out of what the seat reads of a stopped task (``both_names.FIELDS``), and the older
    workspace's stop is lost."""
    pair = Pair(tmp_path)
    runs: list[dict[str, Any]] = []
    pair.now(*CASES[case][0])
    owed = pair.on_seat("seed")["owed"]
    stopped = pair.on_seat("seed_kinds")
    for (op, task), versions in zip(sorted(stopped.items()), CASES[case], strict=True):
        pair.now(*versions)
        kind = "medchron" if op == "chron" else op
        runs.append({"run": f"{op}-1", "step": "work", "usd": 1.5, "basis": "reported", "models": {"m": 1.5},
                     "at": "2026-12-30T10:00:00Z", "resumes": "", "of": "", "work_kind": kind})  # fmt: skip
        report = {"request": owed, "begun_at": "2026-12-30T09:00:00Z", "ended": "", "delivered": False, "form": "",
                  "change": "", "kinds": [], "counts": {"files": 1}, "runs": runs}  # fmt: skip
        assert pair.request("usage_report", requests=[report]) == {"ok": True, "kept": [owed], "unknown": []}
        assert pair.on_seat("usage") == [[run["run"], run["work_kind"]] for run in runs]

        stop = {"task_id": task, "kind": kind, "stop_code": "draft_check_failed"}
        its_own = seat_names.said_before(stop) if _asks(pair.workspace, SAYS_JOB) else stop
        assert pair.ask("handover_stop_open", record=its_own) == {"ok": True, "opened": True}


@pytest.mark.parametrize("late", [False, True], ids=["in_time", "too_late"])
@pytest.mark.parametrize("case", list(CASES) if os.environ.get(OLD_ENV) else ["release_seat_first"])
def test_a_task_saved_before_the_restart_is_finished_after_it(tmp_path: Path, case: str, late: bool) -> None:
    """A chronology and a litigation list whose rows ended just before the Machine stopped, on one release, are closed
    by the next one's own look: answered once, or, too late to answer, SMD told once, which the release before may have
    done already. What the first left on the task's file is what the second needs, and the third asks for nothing more.
    """
    begun, finished, asked_again = CASES[case]
    pair = Pair(tmp_path)
    pair.now(*begun)
    seeded = pair.on_seat("seed_kinds")
    pair.now(*begun)
    kinds = {op: seeded[op] for op in ("chron", "litigation")}
    digest = ""
    for op, task in kinds.items():
        assert pair.ask(f"{op}_take", task=task)["ok"]
        digest = pair.on_seat("save", op, task).get("digest") or digest
        if late:
            pair.on_seat("look", op, "stopped")
        assert pair.on_seat("answered", op, task)["state"]["state"] == "workrunner"

    pair.now(*finished)
    assert digest and pair.on_seat("digest", kinds["chron"]) == digest  # so the workspace's own confirm still holds
    for op in kinds:
        pair.on_seat("look", op)
    ended = {op: pair.on_seat("answered", op, task) for op, task in kinds.items()}
    for op, got in ended.items():
        assert got["state"]["state"] == "delivered" and got["queued"] is False, got
        assert got["wake"] is (None if late else True), got
        assert got["state"]["reason"] == ("ended_too_long_ago_to_answer" if late else None), got
        assert got["told"] == (["wake_lost:ended_too_long_ago_to_answer"] if late else []), got
        assert got["pages"] == (len(kinds) if late else 0), got
        if op == "chron" and not late:
            assert got["state"]["delivered_by"] == "workrunner" and not got["left"], got

    pair.now(*asked_again)
    for op in kinds:
        pair.on_seat("look", op)
    assert {op: pair.on_seat("answered", op, task) for op, task in kinds.items()} == ended
