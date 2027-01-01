"""Requests worked by the workspace's roles, in the hourly triage (bin/lib/work_health_workspace_eight.py, read in
work_health_workspace_tasks.py's listing). `fly` is replaced by a fake runner; every id, code and time is invented. The
lines themselves come from document_deliverables.record.listed, tested in document_deliverables/tests/test_eight.py."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bin.lib import work_health as wh
from bin.lib import work_health_workspace_eight as eight
from bin.lib import work_health_workspace_preferences as prefs
from bin.lib import work_health_workspace_tasks as tasks

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
ROW, OTHER = "01" + "E" * 24, "01" + "F" * 24
HOUR = 3600


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "operator" / "ops-machine"
    d.mkdir(parents=True, exist_ok=True)
    (d / "workspaces.json").write_text(
        json.dumps({"workspaces": {"example-firm": {"app": "ops-example-firm", "seat_app": "hermes-example-firm"}}})
    )
    return tmp_path


def _look(tmp_path: Path, lines: str, *, listed: bool = True, state: str = "started", now: datetime = NOW, calls=None):
    end = "EIGHTLISTED\n" if listed else ""
    listing = f"VOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\n{lines}{end}LISTED\n"

    def run(argv, env):
        if calls is not None:
            calls.append(argv)
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": state}])
        return 0, listing

    return tasks.items(_repo(tmp_path), now, tmp_path / "c.json", run)


@pytest.mark.parametrize("how", ["person:still_wrong", "person:value_error", "stopped:seat_error:no_answer"])
def test_a_request_given_to_smd_or_failed_is_one_item_by_its_row_and_code(tmp_path: Path, how: str) -> None:
    items, gaps = _look(tmp_path, f"EIGHT {ROW} confirm 60 {how} -\n")
    (it,) = items
    assert (it.seat, it.kind, gaps) == ("example-firm", eight.GIVEN_KIND, {})
    assert ROW in it.what and f"({how.partition(':')[2]})" in it.what and "ops example-firm" in it.todo
    (later,), _ = _look(tmp_path, f"EIGHT {ROW} confirm {5 * HOUR} {how} -\n", now=NOW + timedelta(hours=5))
    assert later.key == it.key  # the same line next hour is "still open", never NEW again
    assert _look(tmp_path, f"EIGHT {ROW} confirm {73 * HOUR} {how} -\n")[0] == []


def test_a_request_filed_or_closed_is_fine(tmp_path: Path) -> None:
    lines = f"EIGHT {ROW} finish 9000 filed -\nEIGHT {OTHER} lead 9000 closed:nothing_asked -\n"
    assert _look(tmp_path, lines) == ([], {})


@pytest.mark.parametrize("how", ["closed:routine_done", "closed:routine_failed"])
def test_a_scheduled_run_that_is_over_is_the_seats_to_tell(tmp_path: Path, how: str) -> None:
    """Read, no gap, and no line here: the seat's line on a failed one, which has its reason, is the one kept."""
    items, gaps = _look(tmp_path, f"EIGHT {ROW} routine 9000 {how} -\n")
    assert (items, gaps) == ([], {})
    assert eight.once([_seat_line("job_failed", ROW), *items]) == [_seat_line("job_failed", ROW)]


def _seat_line(kind: str, task: str) -> wh.Item:
    return wh.item("example-firm", kind, f"lane:{task}", NOW, "the seat's line", "look", task=task)


@pytest.mark.parametrize("line", [f"{3 * HOUR} open -", "60 person:routine_unfinished -"])
@pytest.mark.parametrize("seat_kind", sorted(eight.SEAT_KINDS))
def test_a_scheduled_run_both_the_seat_and_the_workspace_list_is_one_line(
    tmp_path: Path, line: str, seat_kind: str
) -> None:
    """A routine's row is the seat's own task. FALSIFIER: return what was found, and a stuck one is told twice an hour.
    Another task's line, and the seat's line on the same task that is not about where it stands, stay."""
    (role,), _ = _look(tmp_path, f"EIGHT {ROW} routine {line}\n")
    others = [_seat_line(seat_kind, OTHER), _seat_line("reply_missing", ROW)]
    assert eight.once([_seat_line(seat_kind, ROW), *others, role]) == [*others, role]
    # its program still going: the workspace says nothing, and the seat's line on a run past its limit is the one kept
    items, _ = _look(tmp_path, f"EIGHT {ROW} routine {3 * HOUR} open run\n")
    assert eight.once([_seat_line(seat_kind, ROW), *items]) == [_seat_line(seat_kind, ROW)]


def test_the_hourly_check_itself_keeps_the_one_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    items, gaps = _look(tmp_path, f"EIGHT {ROW} routine {3 * HOUR} open -\n")
    monkeypatch.setattr(tasks.shutil, "which", lambda _name: "/invented/fly")
    monkeypatch.setattr(tasks, "items", lambda *a, **k: (items, gaps))
    out = [_seat_line("job_stuck", ROW), _seat_line("job_stuck", OTHER)]
    tasks.check(_repo(tmp_path), NOW, out, {})
    assert [(i.kind, i.task) for i in out] == [("job_stuck", OTHER), (eight.STALLED_KIND, ROW)]


def test_an_open_request_that_has_not_moved_for_two_hours_is_an_item(tmp_path: Path) -> None:
    lines = f"EIGHT {ROW} lead-again {3 * HOUR} open -\nEIGHT {OTHER} worker {2 * HOUR - 60} open -\n"
    (it,), gaps = _look(tmp_path, lines)
    assert (it.kind, gaps) == (eight.STALLED_KIND, {}) and it.onset == NOW - timedelta(hours=3)
    assert ROW in it.what and "3 hours (at the step lead-again)" in it.what
    (new,), _ = _look(tmp_path, f"EIGHT {ROW} - {3 * HOUR} open -\n")
    assert "before its first step" in new.what


def test_an_open_request_is_left_alone_while_its_run_goes_on(tmp_path: Path) -> None:
    """FALSIFIER: read past the last field, and every chronology's measured run is a false alarm. A listing from a
    Machine since stopped is no run going."""
    line = f"EIGHT {ROW} worker {9 * HOUR} open run\n"
    assert _look(tmp_path, line) == ([], {})
    calls: list = []
    (it,), _ = _look(tmp_path, "", state="stopped", now=NOW + timedelta(hours=3), calls=calls)
    assert it.kind == eight.STALLED_KIND and "3 hours" in it.what
    assert not any(c[1:3] == ["ssh", "console"] for c in calls)  # never woken


def test_a_request_waiting_for_the_firms_yes_is_never_an_item(tmp_path: Path) -> None:
    """The seat's own line says it. FALSIFIER: read it as the seat's own hold, and SMD is told to mend the seat."""
    for word in ("awaiting_approval", "seat_error_awaiting_approval"):
        assert _look(tmp_path, f"EIGHT {ROW} - {50 * HOUR} stopped:{word} -\n") == ([], {})


def test_a_listing_that_did_not_run_is_a_gap_never_none(tmp_path: Path) -> None:
    items, gaps = _look(tmp_path, f"EIGHT {ROW} worker 60 person:cost_limit -\n", listed=False)
    assert items == [] and gaps == {"example-firm": [eight.GAP]}


def test_a_record_that_cannot_be_read_is_never_fine(tmp_path: Path) -> None:
    lines = f"EIGHT {ROW} unreadable 60 closed -\nEIGHT {OTHER} unreadable {3 * HOUR} open -\n"
    items, _ = _look(tmp_path, lines)
    assert sorted(i.kind for i in items) == [eight.STALLED_KIND, eight.GIVEN_KIND][::-1]
    assert any("cannot be read" in i.what for i in items)


@pytest.mark.parametrize(
    "bad",
    [
        f"EIGHT {ROW} worker 60 person:Jane Sample -",
        f"EIGHT {ROW} worker 60 person:Sample -",
        "EIGHT Sample-Demand worker 60 open -",
        f"EIGHT {ROW} worker soon open -",
        "EIGHT",
    ],
)
def test_a_line_that_is_not_ids_and_codes_is_refused_counted_and_never_echoed(tmp_path: Path, bad: str) -> None:
    items, gaps = _look(tmp_path, f"{bad}\nEIGHT {OTHER} worker 60 person:cost_limit -\n")
    assert [OTHER in i.what for i in items] == [True]  # it hides no other
    (said,) = gaps["example-firm"]
    assert said.startswith("1 request line(s)")
    kept = said + "".join(i.what + i.todo + i.key for i in items) + (tmp_path / "c.json").read_text()
    assert "Sample" not in kept and "soon" not in kept


def test_the_listing_is_asked_for_the_seats_own_app(tmp_path: Path) -> None:
    """Without the app, a request no agent has begun may be left out (document_deliverables/record.py)."""
    calls: list = []
    _look(tmp_path, "", calls=calls)
    (listing,) = [c[-1] for c in calls if c[1:3] == ["ssh", "console"]]
    assert "-m document_deliverables.record --seat-app" in listing and listing.rstrip("'\"").endswith(
        "tasks hermes-example-firm"
    )


def test_the_shell_half_run_for_real(tmp_path: Path) -> None:
    """The command in a scratch home: the module started from the checkout with the app it was given, and with no
    checkout no EIGHTLISTED (a gap), never a failure."""

    def run() -> subprocess.CompletedProcess[str]:
        argv = ["bash", "-c", eight.COMMAND + "echo LISTED", "tasks", "hermes-example-firm"]
        env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - runs our own listing in tmp_path

    assert (run().returncode, run().stdout) == (0, "LISTED\n")
    py = tmp_path / "dev/ss-console/operator/runners/tasks/.venv/bin/python"
    py.parent.mkdir(parents=True)
    py.write_text('#!/bin/sh\necho "$PWD $PYTHONPATH $*"\n')
    py.chmod(0o755)
    assert run().stdout == "LISTED\n"  # a python, and no stamp: a venv whose making never ended
    (py.parents[1] / ".jobs-pins.sha256").write_text("invented\n")
    said = run().stdout.splitlines()[0]
    top = f"{tmp_path}/dev/ss-console/operator"
    assert said.endswith(
        f"{top} {top}:{top}/runners/tasks:{top}/runners/jobs -m eight.record --seat-app hermes-example-firm"
    )


def test_a_request_smd_closed_with_a_reason_is_no_longer_listed(tmp_path: Path) -> None:
    """2026-12-30: two requests closed in work-health-closed.yaml were still listed an hour later."""
    contracts = tmp_path / "operator" / "contracts"
    contracts.mkdir(parents=True)

    def close(seat: str) -> None:
        entry = f"  - seat: {seat}\n    job: {ROW}\n    reason: nothing was asked\n"
        (contracts / wh.CLOSED_PATH.name).write_text(f"closed:\n{entry}")

    given = "".join(f"EIGHT {r} confirm 60 person:still_wrong -\n" for r in (ROW, OTHER))
    kept = f"PREFERENCE {int(NOW.timestamp())} {ROW} not_kept\n"
    close("another-firm")
    assert sorted((i.kind, i.task) for i in _look(tmp_path, given + kept)[0]) == [
        (eight.GIVEN_KIND, ROW),
        (eight.GIVEN_KIND, OTHER),
        (prefs.KIND, ROW),
    ]
    close("example-firm")
    assert [i.task for i in _look(tmp_path, given + kept)[0]] == [OTHER]
    # One still open is listed all the same: closing it here stops nothing on the workspace.
    (still,) = _look(tmp_path, f"EIGHT {ROW} worker {3 * HOUR} open -\n")[0]
    assert (still.kind, still.task) == (eight.STALLED_KIND, ROW)
