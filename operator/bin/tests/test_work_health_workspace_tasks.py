"""The waiting hand-work tasks check in the hourly triage (bin/lib/work_health_workspace_tasks.py,
work-health.py --machines): nothing a held task leaves for a person sits unseen (the Captain, 2026-12-14).
`fly` is replaced by a fake runner; every name and time is invented."""

from __future__ import annotations

import json
import os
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


def _runner(
    listing: str, state: str = "started", calls: list | None = None, stock: str = "STOCKRUN 0 off\nSTOCKLISTED\n"
):
    def run(argv, env):
        if calls is not None:
            calls.append(argv)
        if argv[1:3] == ["machine", "list"]:
            return 0, json.dumps([{"id": "m1", "state": state}])
        if argv[1:3] == ["ssh", "console"] and "stock_keeper health" in argv[-1]:
            return 0, stock + "STOCKEND\n"  # the library keeper's own reading (work_health_workspace_stock)
        if argv[1:3] == ["ssh", "console"]:
            return 0, listing
        return 1, ""

    return run


def test_a_task_nobody_took_past_the_bound_is_a_miss(tmp_path: Path) -> None:
    """FALSIFIER: without this check a hand-work task sits in ~/inbox with nothing telling anyone."""
    listing = f"TASK {_at(3)} - pending-20261214T150000-{ROW}.md\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"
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


def _listed(home: Path, tmp_path: Path) -> dict[str, bool]:
    """The listing command run for real on a scratch home: {task file: whether it reads as over}."""
    stat = tmp_path / "bin" / "stat"
    stat.parent.mkdir(exist_ok=True)
    stat.write_text("#!/bin/sh\necho 1700000000\n")
    stat.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{stat.parent}:/usr/bin:/bin"}
    done = subprocess.run(["bash", "-c", tasks.LIST], env=env, capture_output=True, text=True, check=True)  # noqa: S603 - the module's own command in a scratch home
    return {t["name"]: t["answered"] for t in tasks.parse(done.stdout) or []}


def test_a_waiting_task_whose_row_was_settled_after_it_is_over(tmp_path: Path) -> None:
    """FALSIFIER: a task left for a person outlived its row's delivery and was listed for ever. Over: the row was
    delivered, or closed another way, after the task was left. Not over: no such mark, a claim that only says the
    run ended (that ending is what leaves the task), or a task left after the row was settled."""
    home = tmp_path / "home"
    (home / "inbox").mkdir(parents=True)
    want = {}

    def task(row: str, mark: str | None, marked: int, over: bool, tail: str = "") -> None:
        name = f"pending-20261215T150000-{row}{tail}.md"
        (home / "inbox" / name).write_text("x")
        os.utime(home / "inbox" / name, (1000, 1000))
        (home / "workrunner" / row).mkdir(parents=True)
        if mark:
            (home / "workrunner" / row / mark).write_text("x")
            os.utime(home / "workrunner" / row / mark, (marked, marked))
        want[name] = over

    task("01AAAAAAAAAAAAAAAAAAAAAAAA", ".DELIVERED", 2000, True)
    task("01BBBBBBBBBBBBBBBBBBBBBBBB", "closed.json", 2000, True)
    task("01CCCCCCCCCCCCCCCCCCCCCCCC", ".DELIVERED", 2000, True, tail="-person")
    task("01DDDDDDDDDDDDDDDDDDDDDDDD", None, 0, False)
    task("01EEEEEEEEEEEEEEEEEEEEEEEE", ".DELIVERED", 500, False, tail="-person")
    task("01FFFFFFFFFFFFFFFFFFFFFFFF", "hand-work.task", 2000, False)
    claims = home / "finisher" / "claims"
    claims.mkdir(parents=True)
    (claims / "01FFFFFFFFFFFFFFFFFFFFFFFF.json").write_text('{"state": "done", "reason": "could_not:x"}')
    assert _listed(home, tmp_path) == want


def test_a_waiting_task_of_a_row_smd_closed_is_not_a_miss(tmp_path: Path) -> None:
    repo, other = _repo(tmp_path), "01JJJJJJJJJJJJJJJJJJJJJJJJ"
    (repo / "operator" / "contracts").mkdir()
    (repo / "operator" / "contracts" / "work-health-closed.yaml").write_text(
        f"closed:\n- {{seat: example-firm, job: {ROW}, reason: answered by hand}}\n"
        f"- {{seat: other-firm, job: {other}, reason: answered by hand}}\n"
    )
    listing = "".join(f"TASK {_at(3)} - pending-20261214T150000-{r}.md\n" for r in (ROW, other)) + "LISTED\n"
    (it,) = tasks.items(repo, NOW, tmp_path / "c.json", _runner(listing))[0]
    assert other in it.key  # closed on another seat only: this one still waits


def test_a_new_document_delivered_with_no_voice_kept_is_a_miss_for_a_day(tmp_path: Path) -> None:
    """FALSIFIER: the lead's route drafted 16 rows with no voice and nothing hourly said so (handed.py). The line
    carries the codes (a voice not read is let through by the check, so it is seen here) and no words."""
    listing = (
        f"NOVOICE {_at(2)} {ROW} voice_not_read\nNOVOICE {_at(30)} 01OLDOLDOLDOLDOLDOLDOLDOLD none\n"
        "NOVOICE 12 01BADBADBADBADBADBADBADBAD Some Words\nVOICELISTED\nSTRUCTURELISTED\nPREFERENCESLISTED\nEIGHTLISTED\nLISTED\n"
    )
    items, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / "c.json", _runner(listing))
    (it,) = items
    assert (it.seat, it.kind, gaps) == ("example-firm", tasks.VOICE_KIND, {}) and ROW in it.key
    assert it.what.startswith("MISS: row") and "(voice_not_read)" in it.what and "ops example-firm" in it.todo


def test_the_voice_listing_prints_nothing_on_a_workspace_with_no_checkout(tmp_path: Path) -> None:
    """The shell half run for real: with no checkout or venv in the home it prints nothing and never fails the
    listing (the judging itself is handed.unvoiced, tested in document_deliverables/support/tests/test_handed.py)."""
    home = tmp_path / "home"
    (home / "workrunner").mkdir(parents=True)
    argv = ["bash", "-c", tasks.NO_VOICE + "echo LISTED"]
    out = subprocess.run(argv, env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)  # noqa: S603 - runs our own listing in tmp_path
    assert (out.returncode, out.stdout) == (0, "LISTED\n")


def test_a_listing_whose_voice_check_did_not_run_is_a_gap_never_a_clean_reading(tmp_path: Path) -> None:
    for listing, gap in (("LISTED\n", True), ("VOICELISTED\nLISTED\n", False)):
        _, gaps = tasks.items(_repo(tmp_path), NOW, tmp_path / f"c{gap}.json", _runner(listing))
        said = [g for lines in gaps.values() for g in lines if "voice not checked" in g]
        assert bool(said) is gap, (listing, gaps)
