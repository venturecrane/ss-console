"""The waiting hand-work tasks check in the hourly triage (bin/lib/work_health_workspace_tasks.py,
work-health.py --machines): nothing a held job leaves for a person sits unseen (the Captain, 2026-12-14).
`fly` is replaced by a fake runner; every name and time is invented."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health_workspace_tasks as tasks

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
ROW = "01HHHHHHHHHHHHHHHHHHHHHHHH"


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "operator" / "ops-machine"
    d.mkdir(parents=True, exist_ok=True)
    (d / "workspaces.json").write_text(
        json.dumps({"workspaces": {"example-firm": {"app": "ops-example-firm", "seat_app": "hermes-example-firm"}}})
    )
    return tmp_path


def _at(hours: float) -> int:
    return int((NOW - timedelta(hours=hours)).timestamp())


def _runner(listing: str, state: str = "started", calls: list | None = None):
    def run(argv, env):
        if calls is not None:
            calls.append(argv)
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": state}])
        if argv[1:3] == ["ssh", "console"]:
            return 0, listing
        return 1, ""

    return run


def test_a_task_nobody_took_past_the_bound_is_a_miss(tmp_path: Path) -> None:
    """FALSIFIER: without this check a hand-work task sits in ~/inbox with nothing telling anyone."""
    listing = f"TASK {_at(3)} - pending-20261214T150000-{ROW}.md\nLISTED\n"
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    (it,) = items
    assert (it.seat, it.kind) == ("example-firm", tasks.KIND) and gaps == {}
    assert it.what.startswith("MISS: a hand-work task") and "3 hours with nobody taking it" in it.what
    assert "ops example-firm" in it.todo and ROW in it.key


def test_a_task_inside_the_bound_or_answered_is_not_a_miss(tmp_path: Path) -> None:
    listing = (
        f"TASK {_at(1)} - pending-20261214T170000-{ROW}.md\n"
        f"TASK {_at(30)} out task-20261213T120000-42.md\n"
        f"TASK {_at(30)} - task-20261214T150000-43.md\n"
        "LISTED\n"
    )
    items, _ = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    assert items == []


def test_a_taken_task_with_no_outcome_past_its_bound_is_a_miss(tmp_path: Path) -> None:
    listing = f"TASK {_at(30)} - task-20261214T080000-44.md\nLISTED\n"
    (it,) = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))[0]
    assert "was taken 10 hours ago and has written no outcome" in it.what


def test_a_stopped_workspace_keeps_its_last_listing_so_the_task_stays_flagged(tmp_path: Path) -> None:
    """A task cannot be taken while its Machine is stopped: the last listing stands, and the Machine is never woken."""
    listing = f"TASK {_at(3)} - pending-20261214T150000-{ROW}.md\nLISTED\n"
    cache = tmp_path / "c.json"
    tasks.items(_repo(tmp_path), NOW, cache, _runner(listing))
    calls: list = []
    items, gaps = tasks.items(_repo(tmp_path), NOW, cache, _runner("", state="stopped", calls=calls))
    assert len(items) == 1 and gaps == {}
    assert not any(c[1:3] == ["ssh", "console"] for c in calls)


def test_a_listing_that_did_not_finish_is_a_gap_never_an_all_clear(tmp_path: Path) -> None:
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner("TASK 1 - pending-x.md\n"))
    assert items == [] and "could not be listed" in gaps["example-firm"][0]


def test_the_listing_command_names_files_and_times_only(tmp_path: Path) -> None:
    """The command itself, run in a scratch home: one line per task file, the answered one marked, no words read."""
    home = tmp_path / "home"
    (home / "inbox").mkdir(parents=True)
    (home / "outbox").mkdir()
    (home / "inbox" / f"pending-20261214T150000-{ROW}.md").write_text("Invented request words.\n")
    (home / "inbox" / "task-20261214T080000-44.md").write_text("x")
    (home / "outbox" / "task-20261214T080000-44.md").write_text("done")
    stat = tmp_path / "bin" / "stat"
    stat.parent.mkdir()
    stat.write_text("#!/bin/sh\necho 1700000000\n")  # GNU stat's -c %Y, the same on any host
    stat.chmod(0o755)
    done = subprocess.run(  # noqa: S603 - bash with the module's own command, in a scratch home
        ["bash", "-c", tasks.LIST],
        env={"HOME": str(home), "PATH": f"{stat.parent}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Invented" not in done.stdout
    assert tasks.parse(done.stdout) == [
        {"name": f"pending-20261214T150000-{ROW}.md", "mtime": 1700000000, "answered": False},
        {"name": "task-20261214T080000-44.md", "mtime": 1700000000, "answered": True},
    ]


def test_a_staged_hand_over_past_an_hour_is_a_miss_in_place_of_its_task(tmp_path: Path) -> None:
    """FALSIFIER: a staged hand-over files nothing and sends nothing; without this it sits until its task's
    two-hour bound, and then reads as an ordinary task."""
    listing = f"TASK {_at(3)} - pending-20261214T150000-{ROW}.md\nSTAGED {_at(1.5)} {ROW}\nLISTED\n"
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    (it,) = items
    assert it.kind == tasks.KIND_STAGED and gaps == {} and ROW in it.key
    assert "staged 90 minutes ago" in it.what and f"~/workrunner/{ROW}/staged/staged.json" in it.todo


def test_a_staged_hand_over_inside_the_hour_is_not_a_miss(tmp_path: Path) -> None:
    listing = f"STAGED {_at(0.5)} {ROW}\nLISTED\n"
    items, _ = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    assert items == []


def test_the_listing_names_a_staged_row_until_it_is_delivered(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "inbox").mkdir(parents=True)
    other = "01JJJJJJJJJJJJJJJJJJJJJJJJ"
    for row in (ROW, other):
        (home / "workrunner" / row / "staged").mkdir(parents=True)
        (home / "workrunner" / row / "staged" / "staged.json").write_text("{}")
    (home / "workrunner" / other / "delivered.json").write_text("{}")
    stat = tmp_path / "bin" / "stat"
    stat.parent.mkdir()
    stat.write_text("#!/bin/sh\necho 1700000000\n")
    stat.chmod(0o755)
    done = subprocess.run(  # noqa: S603 - bash with the module's own command, in a scratch home
        ["bash", "-c", tasks.LIST],
        env={"HOME": str(home), "PATH": f"{stat.parent}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert tasks.parse_staged(done.stdout) == [{"row": ROW, "mtime": 1700000000}]
    assert tasks.parse(done.stdout) == []
