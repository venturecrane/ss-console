"""A release pauses a running task instead of waiting on it, the fleet side (drain.py).

Each test names its falsifier. The rows: an idle seat; one drafting task whose
kind code the release does not change (drain written, then idle once paused,
deployed); the same task when the release names no fingerprint (no drain); a
drafting task beside a chronology or a gateway turn (no drain); a paused task
judged against the release's fingerprint (equal idle, different busy); an older
seat that ignores the key (busy to the bound, skipped, marker cleared); and a
rollback that keeps the marker until its verdict.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bin.lib import work_kinds
from bin.lib.fleet import busy, drain
from bin.lib.fleet.r2 import bundle_manifest_key
from bin.lib.fleet.rollout import OFF_MARK, ImageRollout
from bin.lib.fleet.runner import Result, ToolingError
from bin.tests.fleet_fakes import FakeFly
from bin.tests.test_fleet_bundles import V1, V2, World

HERE = Path(busy.__file__).resolve().parent
FP_A = "a" * 64
FP_B = "b" * 64
WORK_KINDS = frozenset({"drafting"})


def _facts(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"lanes": [], "children": [], "crons": [], "errors": []}
    base.update(kw)
    return base


def _child(file: str = "drafting-child.pid", pid: str = "41") -> dict[str, Any]:
    return {"file": file, "pid": pid, "alive": True}


def _beat(file: str = "drafting-heartbeat.json", running: str | None = "job-1", **kw: Any) -> dict[str, Any]:
    return {"file": file, "age_s": 5, "running": running, "wakes_pending": 0, "daemon_alive": True, **kw}


DRAFTING = _facts(children=[_child()], lanes=[_beat()])
PAUSED_A = _facts(
    lanes=[_beat(running=None, paused_for_release=[{"task_id": "job-1", "work_kind": "drafting", "fingerprint": FP_A}])]
)
TURN = {"file": "g", "alive": True, "live": {"active_agents": 1, "active_work": ["chat"]}}


def _judge(target: dict[str, str] | None) -> Any:
    return lambda f: busy.decide(f, target=target)


# -- the configuration ------------------------------------------------------------------
def test_the_drain_list_is_valid_and_holds_no_work_kind_that_re_pays_work() -> None:
    # FALSIFIER: list a kind of work the contract does not declare, or list records,
    # whose checkpoints do not save paid work yet, and this fails.
    listed = drain.load_work_kinds()
    assert listed == {"drafting", "medchron"}
    assert listed <= set(work_kinds.QUEUED_KINDS)
    assert "records" not in listed


def test_a_drain_list_naming_an_unknown_work_kind_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "d.yaml"
    bad.write_text("lanes: [drafting, chronology]\n")
    with pytest.raises(ToolingError, match="not queued kinds of work"):
        drain.load_work_kinds(bad)
    assert drain.load_work_kinds(tmp_path / "absent.yaml") == frozenset()


@pytest.mark.parametrize(
    "key", ["work_kind_fingerprints", "lane_fingerprints"]
)  # the second: published before 2026-12-30
def test_manifest_fingerprints_are_read_only_when_well_formed(key: str) -> None:
    assert drain.work_kind_fingerprints({key: {"drafting": FP_A, "records": "not hex!"}}) == {"drafting": FP_A}
    assert drain.work_kind_fingerprints({"name": "jobs"}) == {} and drain.work_kind_fingerprints(None) == {}


# -- the judgement ----------------------------------------------------------------------
def test_an_idle_seat_asks_for_no_drain() -> None:
    assert not busy.decide(_facts(), target={"drafting": FP_A}).busy
    assert drain.drain_for(_facts(), WORK_KINDS, {"drafting": FP_A}, _judge({"drafting": FP_A})) == {}


def test_a_drafting_task_whose_work_kind_code_is_unchanged_is_asked_to_pause() -> None:
    # FALSIFIER: have drain_for ignore the heartbeat's `running` and the task's own
    # beat is "other work": no drain is ever written.
    target = {"drafting": FP_A}
    assert busy.decide(DRAFTING, target=target).busy
    assert drain.drain_for(DRAFTING, WORK_KINDS, target, _judge(target)) == {"drafting": FP_A}


def test_no_drain_when_the_release_names_no_fingerprint_for_the_work_kind() -> None:
    # An older target bundle (no work_kind_fingerprints): the seat cannot compare, so nothing pauses.
    for target in (None, {}, {"records": FP_A}):
        assert drain.drain_for(DRAFTING, WORK_KINDS, target, _judge(target)) == {}


@pytest.mark.parametrize(
    "other",
    [
        {"children": [_child(), _child("child.pid", "9")]},  # a chronology runs too
        {"gateways": [TURN]},  # an email being answered
        {"crons": [{"name": "op-managed:slot", "next_in_s": 30}]},
        {"errors": ["state.db unreadable"]},
        {"lanes": [_beat(), _beat(running=None, wakes_pending=1)]},  # a notice not yet sent
        {"children": [_child(), _child("litigation-child.pid", "8")]},  # an unlisted kind of work
    ],
)
def test_no_drain_while_anything_else_holds_the_release(other: dict[str, Any]) -> None:
    # FALSIFIER: pause whenever a listed kind of work runs, and a drafting task is paused
    # under a chronology that will hold the release for hours anyway.
    facts = _facts(children=[_child()], lanes=[_beat()])
    facts.update(other)
    target = {"drafting": FP_A, "litigation": FP_A, "medchron": FP_A}
    assert drain.drain_for(facts, WORK_KINDS, target, _judge(target)) == {}


def test_a_paused_task_is_idle_only_for_the_fingerprint_it_paused_under() -> None:
    # FALSIFIER: count every paused task as idle, and a tick whose kind code differs
    # deploys over a task that then resumes on code it never ran.
    assert not busy.decide(PAUSED_A, target={"drafting": FP_A}).busy
    changed = busy.decide(PAUSED_A, target={"drafting": FP_B})
    assert changed.busy and "paused task job-1 would resume on changed kind code" in changed.reasons[0]
    unknown = busy.decide(PAUSED_A)
    assert unknown.busy and "names no fingerprint" in unknown.reasons[0]
    # A paused task on changed code is other work: a second drafting task is not paused under it.
    both = dict(PAUSED_A, children=[_child()])
    assert drain.drain_for(both, WORK_KINDS, {"drafting": FP_B}, _judge({"drafting": FP_B})) == {}


def test_a_paused_task_said_in_the_names_before_is_the_same_task() -> None:
    # FALSIFIER: read only task_id and work_kind, and an older seat's paused task can never be judged: no release lands.
    said = [{"task_id": "job-1", "work_kind": "drafting", "fingerprint": FP_A}]
    old = [{"job_id": "job-1", "lane": "drafting", "fingerprint": FP_A}]
    new, known = (drain.paused_tasks(_facts(lanes=[_beat(running=None, paused_for_release=r)])) for r in (said, old))
    assert new == known == (said, [])


def test_a_paused_task_record_that_cannot_be_read_is_busy() -> None:
    for record in ([{"task_id": "j", "work_kind": "drafting"}], {"task_id": "j"}):
        facts = _facts(lanes=[_beat(running=None, paused_for_release=record)])
        assert busy.decide(facts, target={"drafting": FP_A}).busy
    # The rollback judgement is unchanged: a paused task is not work a restart cuts off.
    assert not busy.decide_rollback(PAUSED_A).busy


# -- the gate ---------------------------------------------------------------------------
class _MarkerFly(FakeFly):
    """Records each marker write's drain (None: no key) and each probe, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[Any] = []

    def run_python(self, app: str, source: str, timeout: float = 90) -> Result:
        if "SMD_QUIESCE" in source and "ARGS = json.loads" in source:
            args = json.loads(json.loads(source.split("ARGS = json.loads(", 1)[1].split(")\n", 1)[0]))
            self.events.append(("set", args.get("drain")) if args["action"] == "set" else "clear")
        else:
            self.events.append("probe")
        return super().run_python(app, source, timeout)


def _gate(fly: FakeFly) -> busy.BusyGate:
    clock = [0.0]

    def sleep(s: float) -> None:
        clock[0] += s

    return busy.BusyGate(fly, "test", sleep=sleep, clock=lambda: clock[0], drain_work_kinds=WORK_KINDS)


def test_the_gate_asks_for_a_pause_then_reads_the_paused_task_as_idle() -> None:
    # FALSIFIER: drop the re-write after drain_for and the first marker is the only
    # one, with no drain: the seat never pauses and the wait runs to its bound.
    fly = _MarkerFly()
    fly.probe_facts["seat-a"] = [DRAFTING, DRAFTING, PAUSED_A]
    gate = _gate(fly)
    gate.set_target("seat-a", {"drafting": FP_A})
    log: list[str] = []
    verdict = gate.wait_idle("seat-a", 600, log.append)
    assert not verdict.busy
    assert fly.events[:3] == [("set", None), "probe", ("set", {"drafting": FP_A})], fly.events
    # Every later renewal keeps the drain, and each probe follows a marker write.
    sets = [e for e in fly.events if isinstance(e, tuple)]
    assert all(d == {"drafting": FP_A} for _, d in sets[1:]), fly.events
    assert all(isinstance(fly.events[i - 1], tuple) for i, e in enumerate(fly.events) if e == "probe")
    assert any("asking drafting to pause" in line for line in log)
    # The pause is said once, with kind, task id and seconds; a seat idle with no pause says nothing.
    assert gate.take_pause_note("seat-a") == (
        "paused for this release: drafting job job-1, idle 60s after the pause was asked"
    )
    assert gate.take_pause_note("seat-a") == ""
    # The marker's end ends the drain: the task carries on if no release follows.
    gate.clear("seat-a")
    gate.renew("seat-a", log.append)
    assert fly.events[-2:] == ["clear", ("set", None)], fly.events


def test_the_gate_withdraws_the_drain_when_other_work_appears() -> None:
    fly = _MarkerFly()
    with_turn = dict(DRAFTING, gateways=[TURN])
    fly.probe_facts["seat-a"] = [DRAFTING, with_turn, PAUSED_A]
    gate = _gate(fly)
    gate.set_target("seat-a", {"drafting": FP_A})
    log: list[str] = []
    assert not gate.wait_idle("seat-a", 600, log.append).busy
    drains = [d for e in fly.events if isinstance(e, tuple) for d in [e[1]]]
    # Each change of what the marker asks (a rewrite that only holds or frees the workspace repeats it).
    changes = [d for i, d in enumerate(drains) if i == 0 or d != drains[i - 1]]
    assert changes[:3] == [None, {"drafting": FP_A}, None], fly.events
    assert any("no longer asking" in line for line in log)


def test_the_rollback_gate_never_writes_a_drain() -> None:
    fly = _MarkerFly()
    fly.probe_facts["seat-a"] = [DRAFTING]
    gate = _gate(fly)
    gate.set_target("seat-a", {"drafting": FP_A})
    assert gate.wait_rollback("seat-a", 60, lambda _: None).busy
    assert all(e == ("set", None) for e in fly.events if isinstance(e, tuple)), fly.events


def test_an_older_seat_that_ignores_the_drain_is_skipped_at_the_bound() -> None:
    # The seat keeps its task running (its image predates the key): the wait is the
    # bound, nothing is killed, and the reason names the kind of work.
    fly = _MarkerFly()
    fly.probe_facts["seat-a"] = [DRAFTING]
    gate = _gate(fly)
    gate.set_target("seat-a", {"drafting": FP_A})
    verdict = gate.wait_idle("seat-a", 120, lambda _: None)
    assert verdict.busy
    # The gate cannot tell a seat that declined (changed kind code, a tasks bundle too
    # old to pause) from one with no safe point yet, so the reason says what it knows.
    # FALSIFIER: blame "no safe point reached" alone and a seat that declined is misread.
    assert (
        "drafting: the seat did not pause it in 120s (no safe point reached, its code changes in this "
        "release, or the seat cannot pause yet); waited as before"
    ) in verdict.reasons


# -- end to end through a bundle release ------------------------------------------------
def _publish_with(w: World, version: str, fingerprints: dict[str, str] | None) -> None:
    w.publish(version)
    key = bundle_manifest_key("jobs", version)
    manifest = json.loads(w.r2.get_bytes(key) or b"{}")
    if fingerprints is not None:
        manifest["work_kind_fingerprints"] = fingerprints
    w.r2.put_bytes(key, json.dumps(manifest).encode())


def _record(w: World) -> list[Any]:
    events: list[Any] = []
    run_python, restart = w.fly.run_python, w.fly.restart

    def rec_run(app: str, source: str, timeout: float = 90) -> Any:
        if "SMD_QUIESCE" in source and "ARGS = json.loads" in source:
            args = json.loads(json.loads(source.split("ARGS = json.loads(", 1)[1].split(")\n", 1)[0]))
            events.append(("set", args.get("drain")) if args["action"] == "set" else "clear")
        else:
            events.append("probe")
        return run_python(app, source, timeout)

    def rec_restart(app: str, machine_id: str | None = None) -> Any:
        events.append("restart")
        return restart(app, machine_id)

    w.fly.run_python = rec_run  # type: ignore[method-assign]
    w.fly.restart = rec_restart  # type: ignore[method-assign]
    return events


def _world(fingerprints: dict[str, str] | None) -> World:
    w = World(["lane-a"])
    w.gate._drain_work_kinds = WORK_KINDS
    _publish_with(w, V1, fingerprints)
    _publish_with(w, V2, fingerprints)
    assert w.run("lane-a", V1).state == "done"
    return w


def test_a_bundle_release_pauses_the_task_deploys_and_clears_after_the_verdict() -> None:
    w = _world({"drafting": FP_A})
    w.fly.probe_facts["lane-a"] = [DRAFTING, PAUSED_A]
    events = _record(w)
    out = w.run("lane-a", V2)
    assert out.state == "done", out.detail
    # The pause is a line in the outcome the tick summary and `fleet status` print.
    # FALSIFIER: drop take_pause_note from BundleRollout.run and no line says a task paused.
    assert out.detail.startswith("paused for this release: drafting job job-1, idle 30s after the pause was asked")
    assert w.store.rollouts and any("paused for this release" in str(r) for r in w.store.rollouts.values())
    assert ("set", {"drafting": FP_A}) in events
    at = events.index("restart")
    assert "clear" not in events[:at] and events[-1] == "clear" and events.count("clear") == 1, events


def test_a_bundle_release_with_changed_work_kind_code_waits_and_skips() -> None:
    # Tick A paused task-1 under FP_A; this release carries FP_B for drafting.
    w = _world({"drafting": FP_B})
    w.fly.probe_facts["lane-a"] = [PAUSED_A]
    events = _record(w)
    out = w.run("lane-a", V2)
    assert out.state == "waiting_idle" and "would resume on changed kind code" in out.detail, out.detail
    assert "restart" not in events and events[-1] == "clear"
    assert all(e == ("set", None) for e in events if isinstance(e, tuple)), events


def test_a_bundle_without_fingerprints_never_drains() -> None:
    w = _world(None)
    w.fly.probe_facts["lane-a"] = [DRAFTING]
    events = _record(w)
    out = w.run("lane-a", V2)
    assert out.state == "waiting_idle" and "no safe point" not in out.detail, out.detail
    assert all(e == ("set", None) for e in events if isinstance(e, tuple)), events
    assert events[-1] == "clear"


def test_a_rolled_back_release_keeps_the_marker_and_its_drain_until_the_verdict() -> None:
    # FALSIFIER: clear the marker when the seat reads idle (before the restart) and
    # a "clear" lands before the rollback restart; the paused task resumes into it.
    w = _world({"drafting": FP_A})
    w.fly.probe_facts["lane-a"] = [DRAFTING, PAUSED_A]
    w.refuses.add("lane-a")
    events = _record(w)
    out = w.run("lane-a", V2)
    assert out.state == "rolled_back", out.detail
    first = events.index("restart")
    second = events.index("restart", first + 1)
    assert "clear" not in events[: second + 1], events
    assert events[-1] == "clear" and events.count("clear") == 1, events


# -- an image release never pauses a task ---------------------------------------------------
class _AlignWithFingerprints:
    """An aligner whose target bundle names the seat's own fingerprints: equal, yet the image changes."""

    def work_kind_fingerprints(self, al: Any) -> tuple[dict[str, str], str]:
        return {"drafting": FP_A}, "lane fingerprints from m/cur.json"


def test_an_image_release_never_writes_a_drain() -> None:
    # Drafting loads its gate checker and soffice from the IMAGE, which no fingerprint
    # covers, and the target bundle can predate the image's commit, so equal
    # fingerprints prove nothing. FALSIFIER: set the aligner's fingerprints as the
    # target in ImageRollout._set_target and a drain is written below.
    fly = _MarkerFly()
    fly.probe_facts["seat-a"] = [DRAFTING]
    gate = _gate(fly)
    roll = ImageRollout.__new__(ImageRollout)
    roll.gate, roll.align, roll.log = gate, _AlignWithFingerprints(), (lambda _: None)  # type: ignore[assignment]
    roll._set_target("seat-a")
    verdict = gate.wait_idle("seat-a", 120, lambda _: None)
    assert verdict.busy
    assert all(e == ("set", None) for e in fly.events if isinstance(e, tuple)), fly.events
    # A task a bundle release paused stays busy for an image release (it would resume on a new image).
    fly2 = _MarkerFly()
    fly2.probe_facts["seat-a"] = [PAUSED_A]
    gate2 = _gate(fly2)
    roll.gate = gate2
    roll._set_target("seat-a")
    assert gate2.wait_idle("seat-a", 60, lambda _: None).busy


def test_a_task_that_ended_on_its_own_is_not_reported_paused() -> None:
    # FALSIFIER: write the note whenever a drain stood at the idle read, and this
    # reads "paused for this release: drafting (no job id reported)".
    fly = _MarkerFly()
    fly.probe_facts["seat-a"] = [DRAFTING, _facts()]
    gate = _gate(fly)
    gate.set_target("seat-a", {"drafting": FP_A})
    assert not gate.wait_idle("seat-a", 600, lambda _: None).busy
    assert gate.take_pause_note("seat-a") == ""


def test_the_pause_line_follows_a_leading_status_prefix() -> None:
    note = "paused for this release: drafting job j, idle 30s after the pause was asked"
    assert drain.lead_with("SEAT DOWN: x; y", note) == f"SEAT DOWN: {note}; x; y"
    assert drain.lead_with("bundle alignment: OFF (why); z", note) == f"bundle alignment: OFF (why); {note}; z"
    assert drain.lead_with("done ok", note) == f"{note}; done ok"
    assert drain.lead_with("done ok", "") == "done ok"
    assert drain.LEADING_PREFIXES[1] == OFF_MARK


# -- the seat-side scripts, run for real ----------------------------------------------------
def _run_src(src: str, tmp: Path) -> str:
    """Run a shipped seat script with only its run dir (and the root chown) rewritten."""
    src = src.replace('"/run/smd-tasks"', json.dumps(str(tmp))).replace("os.chown(tmp, 0, 0)", "pass")
    proc = subprocess.run(
        [sys.executable, "-I", "-"], input=src, capture_output=True, text=True, timeout=30, check=False
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _remote(name: str, tmp: Path) -> str:
    return _run_src((HERE / name).read_text(encoding="utf-8"), tmp)


def test_the_marker_writer_adds_the_drain_key_only_when_asked(tmp_path: Path) -> None:
    # FALSIFIER: drop the drain branch in remote_quiesce.set_marker and the seat never sees the ask.
    _run_src(busy.quiesce_source("set", "fleet:t", 9e9, "r", drain_work_kinds={"drafting": FP_A}), tmp_path)
    assert json.loads((tmp_path / "quiesce").read_text())["drain"] == {"drafting": FP_A}
    _run_src(busy.quiesce_source("set", "fleet:t", 9e9, "r"), tmp_path)
    assert "drain" not in json.loads((tmp_path / "quiesce").read_text())


def test_the_probe_reports_paused_tasks_from_the_work_kind_heartbeat(tmp_path: Path) -> None:
    entry = {"task_id": "job-1", "work_kind": "drafting", "fingerprint": FP_A}
    (tmp_path / "drafting-heartbeat.json").write_text(json.dumps({"pid": 1, "paused_for_release": [entry]}))
    (tmp_path / "litigation-heartbeat.json").write_text(json.dumps({"pid": 1}))  # a seat before the field
    facts = busy.parse_probe(_remote("remote_busy_probe.py", tmp_path))
    beats = {lane["file"]: lane["paused_for_release"] for lane in facts["lanes"]}
    assert beats == {"drafting-heartbeat.json": [entry], "litigation-heartbeat.json": []}
    assert drain.paused_tasks(facts) == ([entry], [])
