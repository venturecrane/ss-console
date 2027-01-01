"""Cross-version task folders: a task one version of the task host started, the
other version carries on, in both directions, over the real broker socket,
each host in its own interpreter.

A release restarts the tasks daemon between two ticks of any task: an old
host's task folder (its ``daemon.json``, envelope, task file, pending wake,
queue markers, ledger row) is resumed by the new host, and on a roll back a
new host's folder is read by the old one. Each case runs one host matrix cell
(``host_matrix_cells.STEPS``, the same seat, broker, gateway and children) with
the kind of work ticked by a worker interpreter (``host_cross_version_worker.py``),
restarted after tick ``k``:

* ``same``: the old version on both sides of the restart (what the fleet did
  before this release, a Machine restart at that point);
* ``old_new``: the old version, then the new one (the release lands);
* ``new_old``: the new version, then the old one (a roll back).

Both mixed runs must record exactly what ``same`` records at every step: the
wire, the audit rows, every ``daemon.json``, the task files, the child
launches, the wakes, the log lines, the run dir's files and what the busy
probe and the kind of work counts read of it.

The old version is the operator tree ``$TASKS_CROSS_VERSION_AS_RELEASED`` names
(``bin/goldens/cross-version-hosts.py --base <sha>`` extracts the merge-base's
and runs this file); unset, both sides are this tree, and the file checks the
instrument itself (a restart at any tick changes nothing a cell records).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from host_cross_version_wording import WORDING, load, only_words, real_ids, reworded
from host_cross_version_worker import REPLY
from host_matrix_cells import CELLS, STEPS, Run
from host_matrix_kit import (
    GOLDENS,
    SLUG,
    build_broker,
    freeze_broker_clock,
    load_allowed,
    seed_random,
    serve,
)
from host_matrix_work_kinds import remove
from records_contract import both_names

OLD_ENV = "TASKS_CROSS_VERSION_AS_RELEASED"
#: The kinds of work checked (comma-separated); unset, every kind of work in ``WORK_KINDS``.
WORK_KINDS_ENV = "TASKS_CROSS_VERSION_KINDS"
TESTS = Path(__file__).resolve().parent
NEW = TESTS.parents[2]
#: A worker: the python its task is started with, then its own version's program.
BOOT = "import runpy, sys; sys.executable = sys.argv[1]; del sys.argv[:2]; runpy.run_path(sys.argv[0], run_name='__main__')"
WORKER = TESTS / "host_cross_version_worker.py"
#: The kinds of work whose host this check holds (the families moved onto the one host).
WORK_KINDS = ("medchron", "demand", "drafting", "library_setup", "litigation", "negotiation")

#: Ticks per cell's steps (``host_matrix_cells.STEPS``); a run that ticks a
#: different number of times fails, so a changed step list cannot go unseen.
TICKS = {
    "delivered": 2,
    "held": 2,
    "failed": 2,
    "no_verdict_usage": 2,
    "stopped_by_smd_running": 2,
    "stopped_by_smd_queued": 2,
    "machine_stop": 3,
    "settings_missing": 3,
    "broker_unreachable": 3,
    "seat_paused": 4,
    "busy": 3,
    "resume_failed": 3,
    "lane_unproven": 3,
    "wake_paused": 3,
    "wake_lost": 7,
    "broker_down_mid_run": 3,
    "orphan_envelope": 1,
    "queued_behind_same_lane": 3,
}
#: The note kind's cells have no run tick (``host_matrix_cells._note_job``).
NOTE_TICKS = {"delivered": 1, "wake_paused": 2, "wake_lost": 6}


#: The parts of a cell's record that are read back from a store.
STORES = ("audit", "daemon")


def _old() -> Path:
    return Path(os.environ.get(OLD_ENV) or NEW)


def _work_kinds() -> tuple[str, ...]:
    raw = os.environ.get(WORK_KINDS_ENV, "")
    return tuple(x for x in raw.replace(",", " ").split() if x) or WORK_KINDS


def _ticks(cell: str) -> int:
    work_kind, ending = cell.split("/")
    return NOTE_TICKS[ending] if work_kind == "note" else TICKS[ending]


#: Without an old tree both sides are this one: the suite then runs one
#: restart per checked kind of work, enough to keep the instrument honest at a fraction
#: of the cost (the full set runs against the merge-base in the goldens job).
SAMPLE = {
    "litigation/delivered": 1,
    "note/wake_paused": 1,
}


def _cases() -> list[tuple[str, int]]:
    every = [(c, k) for c in CELLS if c.split("/")[0] in _work_kinds() for k in range(1, _ticks(c))]
    if os.environ.get(OLD_ENV):
        return every
    return [(c, k) for c, k in every if SAMPLE.get(c) == k]


def _pythonpath(tree: Path) -> str:
    """One version's runner ahead of everything, then its own test kit: each calls the code
    by the names that version has."""
    roots = [
        tree / "runners/tasks",
        *(tree / "connectors" / c for c in ("_sdk", "_contract", "smokeball")),
        tree / TESTS.relative_to(NEW),
    ]
    return os.pathsep.join(str(r) for r in roots)


#: What a boot renames in the runner's folder to the name its own release uses, and leaves a link under the other
#: (``templates/entrypoint-work-kinds.sh``): each release's word for a kind of work and for a task, and the names made
#: of them. ``test_workspace_cross_version.py`` runs the real block.
SAYS = dict(p.split("-") for p in ("lane-jobs", "kind-tasks"))
PARTS = ("proofs", "holds", "proofs.yaml", "proofs.runtime.json")
QUEUES = ("", "demand-", "drafting-", "litigation-", "negotiation-")


def _names(word: str) -> list[str]:
    return [f"{word}-{part}" for part in PARTS] + [queue + SAYS[word] for queue in QUEUES]


def _boot(tree: Path, run_dir: Path) -> None:
    """A version starts on the seat: the folders and files the other one named take the names it reads."""
    said = (tree / "runners/tasks/tasks/work_kind_proof.py").read_text(encoding="utf-8")
    found = re.search(r'^HOLDS_DIR = "(\w+)-holds"$', said, re.M)
    assert found, f"{tree}: no name for its holds folder"
    [other] = set(SAYS) - {found[1]}
    for was, now in zip(_names(other), _names(found[1])):
        here, there = run_dir / was, run_dir / now
        if there.is_symlink():
            there.unlink()
        if here.exists() and not here.is_symlink():
            assert not there.exists(), f"both {was} and {now} are there"
            here.rename(there)
            if there.is_dir() and there.name.endswith(SAYS[found[1]]):  # a task's saved files name its folder in full
                here.symlink_to(now)


class CrossRun(Run):
    """A host matrix cell whose kind of work ticks in a worker interpreter, one worker
    per entry of ``plan`` (a fresh worker is a restart)."""

    def __init__(self, tmp_path: Path, mp: Any, cell: str, plan: list[tuple[str, Path]]) -> None:
        work_kind, ending = cell.split("/")
        super().__init__(tmp_path, mp, work_kind, ending)
        self.plan = plan
        self.n = 0
        self.proc: subprocess.Popen[str] | None = None
        self.worker: tuple[str, Path] | None = None

    def _start(self, worker: tuple[str, Path]) -> None:
        env = {**os.environ, "PYTHONPATH": _pythonpath(worker[1]), "PYTHONDONTWRITEBYTECODE": "1"}
        self.proc = subprocess.Popen(  # noqa: S603 - this tree's own worker, over a fixed argv
            # -P: never the folder it is started from, whose ``tasks`` would come before the version it is asked to run.
            [sys.executable, "-P", "-c", BOOT, str(self._python(worker[1])), str(worker[1] / WORKER.relative_to(NEW))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        self._send(self._worker_init())
        self.worker = worker

    def _worker_init(self) -> dict[str, Any]:
        """What a worker of either version is told: the kind of work goes by the name each one asks for."""
        kind = self.work_kind_name
        return {"root": str(self.seat.root), "sock_dir": str(self.seat.sock_dir), "work_kind": kind, "lane": kind,
                "slug": SLUG, "now": self.seat.clock()}  # fmt: skip

    def _python(self, tree: Path) -> Path:
        """The python a worker starts its task with, on the worker's own version. The task's environment is an allowed
        list without ``PYTHONPATH``, so the kit's plain interpreter would run every version's task on this tree."""
        at = self.seat.root.parent / f"python-{'new' if tree == NEW else 'old'}"
        at.write_text(
            f'#!/bin/sh\nPYTHONPATH={shlex.quote(_pythonpath(tree))} exec {shlex.quote(sys.executable)} "$@"\n'
        )
        at.chmod(0o755)
        return at

    def stop(self) -> None:
        if self.proc is not None:
            assert self.proc.stdin is not None
            self.proc.stdin.close()
            assert self.proc.wait(timeout=120) == 0, "the worker failed"
            self.proc = None

    def snap(self, *args: Any, **how: Any) -> None:
        """The matrix's record of a step, less the links a boot left: each is a second name for a folder it lists."""
        links = {p: p.readlink() for p in self.seat.run_dir.iterdir() if p.is_symlink()}
        for p in links:
            p.unlink()
        super().snap(*args, **how)
        for p, to in links.items():
            p.symlink_to(to)

    def _send(self, doc: dict[str, Any]) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(doc) + "\n")
        self.proc.stdin.flush()

    def _reply(self) -> dict[str, Any]:
        assert self.proc is not None and self.proc.stdout is not None
        for line in self.proc.stdout:
            if line.startswith(REPLY):
                return json.loads(line[len(REPLY) :])
        raise AssertionError(f"the worker ended without answering (exit {self.proc.wait()})")

    def tick(self, label: str = "tick") -> None:
        worker = self.plan[min(self.n, len(self.plan) - 1)]
        self.n += 1
        if worker != self.worker:
            self.stop()
        _boot(worker[1], self.seat.run_dir)  # each tick: a cell writes its proofs file under this tree's name for it
        if worker != self.worker:
            self._start(worker)
        # The Machine-stop cell sets ``stopping`` to its child-under-way test
        # (a function of the run dir), then back to a constant False.
        names = getattr(getattr(self.work_kind.stopping, "__code__", None), "co_names", ())
        self._send({"now": self.seat.clock(), "ending": self.launches.ending, "stopping": "glob" in names})
        reply = self._reply()
        self.launches.rows.extend(reply["launches"])
        self.handler.lines.extend(reply["log"])
        self.snap(label, reply["result"])


def _run(tmp_path: Path, mp: Any, cell: str, plan: list[tuple[str, Path]]) -> list[dict[str, Any]]:
    """``host_matrix_cells.run_cell`` with the kind of work in workers."""
    import logging

    r = CrossRun(tmp_path, mp, cell, plan)
    r.setup()
    r.broker = build_broker(r.seat)
    freeze_broker_clock(mp, r.seat)
    seed_random(mp)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            STEPS[r.ending](r)
            r.stop()
    finally:
        if r.proc is not None:
            r.proc.kill()
        logging.getLogger("tasks").removeHandler(r.handler)
        remove(r.sock_dir)
    assert r.n == _ticks(cell), f"{cell} ticked {r.n} times; TICKS says {_ticks(cell)}"
    return json.loads(json.dumps(r.steps, sort_keys=True))


def _texts() -> dict[str, str]:
    """The texts this PR words anew, less those the merge-base tree already listed."""
    if not os.environ.get(OLD_ENV):
        return {}
    theirs = load(_old() / "runners/tasks/tests" / WORDING)
    return {was: now for was, now in load(TESTS / WORDING).items() if theirs.get(was) != now}


def _recorded(steps: Any, texts: dict[str, str] | None = None) -> Any:
    """A run's record by today's names. Its ids are put back in their real form first: only a real one is ours."""
    return reworded(_said_today(real_ids(steps)), texts or {})


def _said_today(x: Any) -> Any:
    """What was recorded, with the names a rename changed as they are said today, so only another difference shows."""
    if isinstance(x, dict):
        asked = {was: now for now, was in (("exclude_task_id", "exclude_job_id"), ("for_task", "for_job"))}
        return {
            ":".join(map(both_names.heard, asked.get(k, k).split(":"))): _said_today(v)
            for k, v in both_names.fields(x).items()
        }
    if isinstance(x, list):
        return [_said_today(v) for v in x]
    if not isinstance(x, str):
        return x
    if x.startswith("{") and x.rstrip().endswith("}"):  # a task's file, recorded as its text
        with contextlib.suppress(ValueError):
            return _said_today(json.loads(x))
    return re.sub(r"\w+", lambda m: both_names.heard(m[0]), x)


#: What this release does store in another spelling, by the end of its key path: the kind a reply is watched for, which
#: every release hears by either name (``both_names.heard`` in ``proof/watch.check_reply_watches``). This list alone
#: excuses a spelling: the goldens' own list also holds entries that would hide any other kept key said anew.
SPELLED_ANEW = (".reply_watch.kind",)
#: And where an alert's key is kept: this release and the one before look for it by either name (``proof/watch.py``).
#: A word neither hears still fails, above, where both runs are judged by today's names.
KEYS_SAID_ANEW = ".proof_alerts."


def _stored(steps: Any, texts: dict[str, str] | None = None) -> Any:
    """What a run left in a store, spelled as it is there: the Record and each task's state. The next release, and the
    one put back over it, read it as it is spelled. (A task's ``job.json`` is each release's own: it writes the file
    afresh before every run.)"""
    return reworded(real_ids([{part: step[part] for part in STORES} for step in steps]), texts or {})


def _diffs(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b)):
            sub = f"{path}.{k}" if path else str(k)
            out += [sub] if (k in a) != (k in b) else _diffs(a[k], b[k], sub)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diffs(x, y, f"{path}.{i}" if path else str(i))]
    return [] if a == b else [path or "<root>"]


def _key(path: str) -> str:
    """A difference's key path: its list indexes blanked, its step (the first
    segment) kept. ``1.wire.3.request.fields.run`` and ``1.wire.2.request.fields.run``
    share one; ``1.wire.3.request.fields.text`` and the bare ``1.wire`` do not."""
    step, _, rest = path.partition(".")
    return ".".join([step, *("#" if seg.isdigit() else seg for seg in rest.split("."))]) if rest else step


def unexcused(found: list[str], allowed: Iterable[str], inherited: Iterable[str] = ()) -> list[str]:
    """The differences no reviewed entry excuses. An entry excuses a difference
    with its own key path in its own step and section, wherever a restart moved
    it in a list, and nothing wider: a whole list (``2.wire``) only when the
    entry names exactly that list. An entry the merge-base tree already carried
    (``inherited``: another change's leftover, cleared after its merge) excuses
    nothing here."""
    keys = {_key(p) for p in set(allowed) - set(inherited)}
    return [d for d in found if _key(d) not in keys]


#: Exact differences a restart onto the other version shows that no
#: same-version golden can (a fresh host's first-tick read of a row the other
#: version recorded), keyed ``<cell file>@<k>@<direction>``. Reviewed with the
#: PR that adds them and cleared after it merges, like an allowed list; each
#: entry must explain a difference in its own case or the case fails.
CROSS_ALLOWED = TESTS / "host_cross_version_allowed.json"


def _reviewed(cell: str, k: int, direction: str) -> tuple[list[str], list[str], list[str]]:
    """(this PR's host-matrix allowed entries for ``cell``, the merge-base
    tree's, this PR's exact cross-version entries for the case less the base's).
    With no old tree both sides are one version and nothing is excused."""
    if not os.environ.get(OLD_ENV):
        return [], [], []
    name = cell.replace("/", "__")
    base = _old() / "runners/tasks/tests/goldens/host_matrix"
    key = f"{name}@{k}@{direction}"
    mine = _cross(CROSS_ALLOWED).get(key, [])
    theirs = _cross(_old() / "runners/tasks/tests" / CROSS_ALLOWED.name).get(key, [])
    return (
        load_allowed(GOLDENS).get(name, []),
        load_allowed(base).get(name, []),
        sorted(set(mine) - set(theirs)),
    )


def _cross(path: Path) -> dict[str, list[str]]:
    if not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {k: list(v) for k, v in doc.items() if not k.startswith("_")}


def _judge(found: list[str], allowed: list[str], inherited: list[str], exact: list[str]) -> list[str]:
    """What fails one case: an unexcused difference, or an exact entry that
    explains none (stale)."""
    left = [d for d in unexcused(found, allowed, inherited) if d not in set(exact)]
    return left + [f"stale cross-version entry: {e}" for e in exact if e not in set(found)]


def test_every_cell_of_the_checked_work_kinds_has_its_cases():
    """MUTATION: a cell of a checked kind with no restart point between its ticks is not checked."""
    cells = [c for c in CELLS if c.split("/")[0] in _work_kinds()]
    assert cells and all(_ticks(c) >= 1 for c in cells)
    assert set(TICKS) == set(STEPS)
    if os.environ.get(OLD_ENV):
        assert {c for c, _k in _cases()} == {c for c in cells if _ticks(c) > 1}
    else:
        assert set(_cases()) == {(c, k) for c, k in SAMPLE.items() if c.split("/")[0] in _work_kinds()}


@pytest.mark.parametrize(("cell", "k"), _cases())
def test_a_task_folder_carries_across_versions(tmp_path, monkeypatch, real_work_kind_gate, cell, k):
    """MUTATION: a host that reads an older or newer task folder differently
    (a state word, a wake, a deferral count, a pending marker) fails here."""
    old, new = ("old", _old()), ("new", NEW)
    plans = {
        "same": [old] * k + [("old again", _old())],
        "old_new": [old] * k + [new],
        "new_old": [new] * k + [("old after", _old())],
    }
    got, texts = {}, _texts()
    for name, plan in plans.items():
        with monkeypatch.context() as mp:  # each run patches the broker's clock and ids afresh
            got[name] = _run(tmp_path, mp, cell, plan)
    for name in ("old_new", "new_old"):
        allowed, inherited, exact = _reviewed(cell, k, name)
        found = _judge(_diffs(_recorded(got["same"], texts), _recorded(got[name], texts)), allowed, inherited, exact)
        assert found == [], f"{name}: {cell} restarted after tick {k}"
        spelled = _diffs(_stored(got["same"], texts), _stored(got[name], texts))
        assert [d for d in spelled if not (d.endswith(SPELLED_ANEW) or KEYS_SAID_ANEW in d)] == [], (
            f"{name}: {cell} stores another spelling"
        )


def test_a_stored_name_said_the_other_way_is_a_difference():
    """MUTATION: judge both runs by today's names alone, and no kept name said anew shows, or excuse an alert's key
    that says a word no release hears."""

    def step(code: str) -> list[dict[str, Any]]:
        return [{"audit": [], "daemon": {"tasks/01A": {"proof_alerts": {f"{code}:1": 1}}}, "wire": []}]

    assert _recorded(step("job_stopped")) == _recorded(step("task_stopped"))
    assert _diffs(_stored(step("job_stopped")), _stored(step("task_stopped"))) != []
    assert _diffs(_recorded(step("job_stopped")), _recorded(step("work_stopped"))) != []


def test_a_listed_wording_excuses_that_text_and_nothing_more():
    """MUTATION: match a listed text by its beginning, or pass a field over, and the planted difference passes."""
    texts = load(TESTS / WORDING)
    assert [was for was, now in texts.items() if was == now or not only_words(was, now)] == []
    assert not only_words("task 1 stopped", "task 2 stopped")

    def step(text: str) -> list[dict[str, Any]]:
        return [{"audit": [{"metadata": {"detail": text}}], "daemon": {"t": {"wake": {"task": text}}}, "log": [text]}]

    for was, now in {**texts, "drafting job 1: stopped": "drafting task 1: stopped"}.items():
        said = {**texts, was: now}
        for read in (_recorded, _stored):
            assert _diffs(read(step(was)), read(step(now))) != []
            assert _diffs(read(step(was), said), read(step(now), said)) == []
            for planted in (now + " ", now[1:], now + " (state: failed)"):
                assert _diffs(read(step(was), said), read(step(planted), said)) != []


def test_a_host_that_reads_a_folder_differently_fails(tmp_path, monkeypatch, real_work_kind_gate):
    """The check can fail: a "new" host that reads the pending wake the old
    host left in ``daemon.json`` one character differently must differ from
    the old host's own restart."""
    import shutil

    mutant = tmp_path / "mutant" / "operator"
    shutil.copytree(
        NEW / "runners/tasks/tasks", mutant / "runners/tasks/tasks", ignore=shutil.ignore_patterns("__pycache__")
    )
    (mutant / "connectors").symlink_to(NEW / "connectors")
    (mutant / TESTS.relative_to(NEW)).symlink_to(TESTS)
    host = mutant / "runners/tasks/tasks/daemon.py"
    text = host.read_text(encoding="utf-8")
    assert text.count('"task": wake["task"]}') == 1
    host.write_text(text.replace('"task": wake["task"]}', '"task": wake["task"] + " "}'), encoding="utf-8")
    runs = {}
    for name, plan in (("same", [("old", NEW), ("old again", NEW)]), ("old_new", [("old", NEW), ("new", mutant)])):
        with monkeypatch.context() as mp:
            runs[name] = _run(tmp_path, mp, "litigation/delivered", plan)
    found = _diffs(runs["same"], runs["old_new"])
    assert any(".wake_posts." in d for d in found), found


# -- the reviewed list excuses a change, never its neighbours (planted) --------------------------


def test_an_entry_the_merge_base_carried_excuses_nothing():
    """(d) Another change's leftover entry (present in the base tree) excuses
    nothing here, and an entry only the base carries excuses nothing either."""
    found = ["1.wire.2.request.fields.run"]
    assert unexcused(found, ["1.wire.2.request.fields.run"], inherited=["1.wire.2.request.fields.run"]) == found
    assert unexcused(found, [], inherited=["1.wire.2.request.fields.run"]) == found
    assert unexcused(found, ["1.wire.4.request.fields.run"]) == []  # a restart moved it two requests on
    assert unexcused(["1.wire.4.request.fields.text"], ["1.wire.4.request.fields.run"]) != []
    assert unexcused(["1.wire"], ["1.wire.4.request.fields.run"]) == ["1.wire"]
    assert unexcused(["2.wire.0.request"], ["1.wire.0.request"]) == ["2.wire.0.request"]


def test_a_stale_cross_version_entry_fails_its_case():
    assert _judge([], [], [], ["3.wire.0.reply.jobs.0.state"]) == [
        "stale cross-version entry: 3.wire.0.reply.jobs.0.state"
    ]
    assert _judge(["3.wire.0.reply.jobs.0.state"], [], [], ["3.wire.0.reply.jobs.0.state"]) == []
