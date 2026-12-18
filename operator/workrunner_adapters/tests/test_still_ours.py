"""bin/ops-monitor's ``held_by_person`` is still_ours.held_by_person, so the paid gate and the monitor never
disagree about whether a person holds a row: the shell function, run as written in bin/ops-monitor, asks the
Python one and gives its answer case by case. Every value is invented."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from workrunner_adapters import still_ours

OPERATOR = Path(__file__).resolve().parents[2]
MONITOR = OPERATOR / "ops-machine" / "bin" / "ops-monitor"
ROW, OTHER, SLUG = "01JINVENTEDROW00000000000A", "01JINVENTEDROW00000000000B", "invented-workspace"


def _shell(home: Path, row: str, py: str = sys.executable) -> bool:
    """bin/ops-monitor's held_by_person, as written, with the repo and interpreter it is given."""
    text = MONITOR.read_text(encoding="utf-8")
    start = text.index("held_by_person() {")
    body = text[start : text.index("\n}\n", start) + 3]
    (home / "logs").mkdir(parents=True, exist_ok=True)
    got = subprocess.run(  # noqa: S603 - a fixed bash over this repo's own function
        ["bash", "-c", f'{body}\nheld_by_person "$1"', "_", row],
        env={"HOME": str(home), "SLUG": SLUG, "REPO": str(OPERATOR.parent), "PY": py, "PATH": "/usr/bin:/bin"},
        check=False,
    )
    return got.returncode == 0


CASES = {
    "nothing": {},
    "a_hand_task_names_it": {"inbox/task-20261215T220000-x.md": f"Invented hand work on {ROW}."},
    "only_the_monitors_task_names_it": {f"inbox/task-monitor-20261215T220000-{ROW}.md": f"Monitor of {ROW}."},
    "a_task_for_another_row": {"inbox/task-20261215T220000-y.md": f"Invented hand work on {OTHER}."},
    "an_ended_hand_task_names_it": {
        "inbox/task-20261215T220000-z.md": f"Invented hand work on {ROW}.",
        "outbox/task-20261215T220000-z.md": "Invented outcome.",
    },
    "another_tasks_outcome_only": {
        "inbox/task-20261215T220000-x.md": f"Invented hand work on {ROW}.",
        "outbox/task-20261215T220000-q.md": "Invented outcome of another task.",
    },
    "a_pending_task_names_it": {f"inbox/pending-20261215T220000-{ROW}.md": f"Not yet taken: {ROW}."},
    "a_seat_folder": {f"work/{SLUG}/seat/{ROW}/": ""},
    "another_rows_seat_folder": {f"work/{SLUG}/seat/{OTHER}/": ""},
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_paid_gate_and_the_monitor_read_a_persons_hold_alike(tmp_path: Path, case: str) -> None:
    for rel, text in CASES[case].items():
        path = tmp_path / rel
        if rel.endswith("/"):
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is _shell(tmp_path, ROW)


def test_a_hand_task_and_a_seat_folder_are_holds_and_the_monitors_own_task_is_not(tmp_path: Path) -> None:
    """The answers themselves, so a change to both copies at once is still seen."""
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / f"task-monitor-20261215T220000-{ROW}.md").write_text(ROW)
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is False
    (tmp_path / "work" / SLUG / "seat" / ROW).mkdir(parents=True)
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is True


def test_the_monitors_hold_test_is_the_python_one_and_only_its_not_held_reads_as_not_held(tmp_path: Path) -> None:
    """FALSIFIER: put a shell copy of the rule back in bin/ops-monitor and the interpreter it is given is never
    asked; read any other code as not held and a check that crashed (1) or was misused (2) frees a held row."""
    log = tmp_path / "asked"
    for code, held in ((0, True), (still_ours.NOT_HELD, False), (1, True), (2, True)):
        fake = tmp_path / f"py{code}"
        fake.write_text(f'#!/bin/sh\necho "$@" >> {log}\nexit {code}\n')
        fake.chmod(0o755)
        assert _shell(tmp_path, ROW, str(fake)) is held
    assert log.read_text().splitlines() == [f"-m workrunner_adapters.still_ours held {ROW} --home {tmp_path}"] * 4


def test_a_hand_task_that_cannot_be_read_is_a_hold(tmp_path: Path) -> None:
    """FALSIFIER: skip a task that cannot be read and a person's row reads as free to the gate and the monitor."""
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "task-20261215T220000-x.md").mkdir()  # a task path that cannot be read as text
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is True
    assert _shell(tmp_path, ROW) is True


def test_a_hold_that_cannot_be_checked_exits_2_and_the_monitor_reads_it_as_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: let the error escape and the check exits 1 by crashing; read 2 as not held and the row is freed."""

    def unreadable(*_a: object, **_k: object) -> bool:
        raise PermissionError("invented: the inbox cannot be listed")

    monkeypatch.setattr(still_ours, "held_by_person", unreadable)
    assert still_ours.main(["held", ROW, "--home", str(tmp_path)]) == still_ours.CANNOT_CHECK == 2


def test_the_hold_cli_says_not_held_with_its_own_code_and_held_with_zero(tmp_path: Path) -> None:
    assert still_ours.NOT_HELD not in (0, 1, still_ours.CANNOT_CHECK)
    assert still_ours.main(["held", ROW, "--home", str(tmp_path)]) == still_ours.NOT_HELD
    (tmp_path / "work" / SLUG / "seat" / ROW).mkdir(parents=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPS_WORKSPACE_SLUG", SLUG)
        assert still_ours.main(["held", ROW, "--home", str(tmp_path)]) == 0


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ("already_delivered", "already_delivered"),
        ("not_the_workspaces", "handover_not_ours"),
        ("no_such_row", "handover_row_no_such_row"),
        ("", "handover_row_unread"),
    ],
)
def test_a_refused_row_read_has_one_spelling_wherever_it_is_read_first(error: str, code: str) -> None:
    """FALSIFIER: spell a closed row's refusal raw in one reader and ops-monitor misses it there."""
    assert still_ours.refused(error) == code


def test_a_hand_task_holds_until_its_session_writes_its_outcome(tmp_path: Path) -> None:
    """FALSIFIER: count a task whose outcome is in the outbox and a row waits forever on a hand session that ended."""
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / "task-20261216T010203-4242.md").write_text(f"Invented hand work on {ROW}.")
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is True
    (tmp_path / "outbox").mkdir()
    (tmp_path / "outbox" / "task-20261216T010203-4242.md").write_text("Invented outcome.")
    assert still_ours.held_by_person(tmp_path, ROW, SLUG) is False
