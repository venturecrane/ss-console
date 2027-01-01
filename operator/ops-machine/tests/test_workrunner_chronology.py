"""A medical chronology taken by the firm's workspace (2026-12-07): which seat rows make one the workspace's,
one chronology claim per workspace, a run that stops at a safe point goes on without counting an attempt, and
a Machine restart before any filing resumes it (any kind) rather than ending it stale."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PICKUP = Path(__file__).resolve().parents[2] / "document_deliverables" / "pickup"
BIN = Path(__file__).resolve().parents[1] / "bin"
CANDIDATES = PICKUP / "candidates.py"
NOW = "2031-03-04T12:00:00Z"

NEW = "01HCNNNNNNNNNNNNNNNNNNNNNN"  # a new chronology, its kind proof revoked: waiting unrun
UPD = "01HCVVVVVVVVVVVVVVVVVVVVVV"  # an update to a delivered one, its kind proof revoked
REDO = "01HCRRRRRRRRRRRRRRRRRRRRRR"  # SMD's redo of a delivered one: stays a hand act
OLD = "01HCKKKKKKKKKKKKKKKKKKKKKK"  # taken by the old route: running there
HELD = "01HCHHHHHHHHHHHHHHHHHHHHHH"  # held on the old route
DONE = "01HCDDDDDDDDDDDDDDDDDDDDDD"  # delivered on the old route
MINE = "01HCWWWWWWWWWWWWWWWWWWWWWW"  # already the workspace's: RUNNING with a workrunner reason
CUT = "01HCXXXXXXXXXXXXXXXXXXXXXX"  # its first SUBMITTED row is outside the read
FRESH = "01HCFFFFFFFFFFFFFFFFFFFFFF"  # noted a minute ago
DRAFT = "01HQQQQQQQQQQQQQQQQQQQQQQQ"  # a drafting task waiting on the seat

KEY_NEW = "lane_unproven: medical-chronology-maintainer"
KEY_UPD = "lane_unproven: medical-chronology-maintainer.update_delivered"


def _m(ts: str, row_state: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"MEDCHRON_TASK_{row_state}", "metadata": json.dumps(md)}


def _submitted(ts: str, task: str, **more: object) -> dict[str, object]:
    """The broker's first SUBMITTED row (medchron_verbs._audit_submitted): counts and ids, no state key."""
    return _m(ts, "SUBMITTED", job_id=task, matter_number="24-118", units=1, allowance_remaining_pages=0, **more)


def _note(ts: str, task: str, state: str, reason: str | None) -> dict[str, object]:
    """A same-state note or a transition (medchron_verbs._record): it carries ``state`` and ``reason``."""
    return _m(ts, state, job_id=task, state=state.lower(), documents=0, pages=0, cents=0, reason=reason, folder_id=None)


CHRON_ROWS = [
    _submitted("2031-03-04T10:00:00Z", NEW),
    _note("2031-03-04T10:00:30Z", NEW, "SUBMITTED", KEY_NEW),
    _submitted("2031-03-04T10:01:00Z", UPD),
    _note("2031-03-04T10:01:30Z", UPD, "SUBMITTED", KEY_UPD),
    _submitted("2031-03-04T10:02:00Z", REDO, redo_of="01HCPPPPPPPPPPPPPPPPPPPPPP", redo_by="scott", redo_why="form"),
    _note("2031-03-04T10:02:30Z", REDO, "SUBMITTED", KEY_NEW),
    _submitted("2031-03-04T10:03:00Z", OLD),
    _note("2031-03-04T10:03:10Z", OLD, "SUBMITTED", KEY_NEW),
    _note("2031-03-04T10:03:20Z", OLD, "SUBMITTED", ""),  # proven again: the note cleared
    _note("2031-03-04T10:03:30Z", OLD, "RUNNING", None),
    _submitted("2031-03-04T10:04:00Z", HELD),
    _note("2031-03-04T10:04:30Z", HELD, "SUBMITTED", KEY_NEW),
    _note("2031-03-04T10:05:00Z", HELD, "HELD", "visit_check: one date"),
    _submitted("2031-03-04T09:00:00Z", DONE),
    _note("2031-03-04T09:00:30Z", DONE, "SUBMITTED", KEY_NEW),
    _note("2031-03-04T09:30:00Z", DONE, "DELIVERED", None),
    _submitted("2031-03-04T10:06:00Z", MINE),
    _note("2031-03-04T10:06:30Z", MINE, "SUBMITTED", KEY_NEW),
    _note("2031-03-04T11:50:00Z", MINE, "RUNNING", "workrunner: running in the firm's workspace"),
    _note("2031-03-04T10:07:30Z", CUT, "SUBMITTED", KEY_NEW),
    _submitted("2031-03-04T11:59:00Z", FRESH),
    _note("2031-03-04T11:59:10Z", FRESH, "SUBMITTED", KEY_NEW),
]

DRAFT_ROWS = [
    {"ts": "2031-03-04T11:00:00Z", "action_type": "DRAFTING_TASK_SUBMITTED",
     "metadata": json.dumps({"job_id": DRAFT, "document_class": "discovery_response", "mode": "draft"})},
]  # fmt: skip


def _candidates(tmp: Path, rows: list[dict[str, object]], workrunner: list[str], finisher: list[str] = ()) -> str:
    ws = {
        "workspaces": {
            "acme-law": {
                "app": "ops-acme-law",
                "seat_app": "hermes-acme-law",
                "finisher": {"enabled_kinds": list(finisher)},
                "workrunner": {"enabled_kinds": workrunner},
            }
        }
    }
    (tmp / "ws.json").write_text(json.dumps(ws))
    (tmp / "rows").mkdir(exist_ok=True)
    (tmp / "rows" / "acme-law.json").write_text(json.dumps(rows))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    return subprocess.run(  # noqa: S603 - this interpreter, the script under test and temp paths; no shell
        [*argv, "--now", NOW], capture_output=True, text=True, check=True
    ).stdout


def _line(task: str, kind: str) -> str:
    return f"CAND\tacme-law\tops-acme-law\t{task}\t{kind}\tworkrunner_queued"


def test_a_waiting_chronology_is_offered_new_or_update_and_nothing_else(tmp_path: Path) -> None:
    out = _candidates(tmp_path, CHRON_ROWS, ["medical_chronology", "revise_medical_chronology"])
    # New and update from the kind key; the workspace's own running task again; never the redo, the old
    # route's running, held or delivered tasks, one whose first row was not read, or one noted a minute ago.
    assert out.splitlines() == sorted(
        [_line(NEW, "medical_chronology"), _line(UPD, "revise_medical_chronology"), _line(MINE, "medical_chronology")]
    )


def test_each_chronology_kind_is_switched_on_by_itself(tmp_path: Path) -> None:
    assert _candidates(tmp_path, CHRON_ROWS, ["revise_medical_chronology"]).splitlines() == [
        _line(UPD, "revise_medical_chronology")
    ]


def test_with_neither_chronology_kind_listed_the_output_is_what_it_was(tmp_path: Path) -> None:
    """Today's state for every workspace: chronology rows on the seat change nothing that is printed."""
    for workrunner, finisher in (([], []), (["discovery_response"], []), (["discovery_response"], ["memo"])):
        before = _candidates(tmp_path, DRAFT_ROWS, workrunner, finisher)
        after = _candidates(tmp_path, DRAFT_ROWS + CHRON_ROWS, workrunner, finisher)
        assert after == before
    assert _candidates(tmp_path, DRAFT_ROWS + CHRON_ROWS, ["discovery_response"]).splitlines() == [
        _line(DRAFT, "discovery_response")
    ]


def _new_shape(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """The same tasks as the broker writes them since 2026-12-07: the kind gate's same-state note on a waiting
    chronology is MEDCHRON_TASK_KIND_HELD (workspace_broker/medchron_take.py WORK_KIND_HELD_AUDIT_TYPE)."""
    out = []
    for r in rows:
        md = json.loads(str(r["metadata"]))
        same = r["action_type"] == "MEDCHRON_TASK_SUBMITTED" and md.get("state") == "submitted"
        out.append({**r, "action_type": "MEDCHRON_TASK_KIND_HELD"} if same else r)
    return out


def test_the_work_kind_note_is_read_in_its_new_row_and_its_old(tmp_path: Path) -> None:
    """A task already waiting on the firm's seat carries the old SUBMITTED note; a task noted after the release
    carries MEDCHRON_TASK_KIND_HELD. FALSIFIER: read only one shape and those tasks are never offered (or a task
    proven again, its note cleared, is offered anyway)."""
    kinds = ["medical_chronology", "revise_medical_chronology"]
    assert any(r["action_type"] == "MEDCHRON_TASK_KIND_HELD" for r in _new_shape(CHRON_ROWS))
    assert _candidates(tmp_path, _new_shape(CHRON_ROWS), kinds) == _candidates(tmp_path, CHRON_ROWS, kinds)


GIVEN = "01HCGGGGGGGGGGGGGGGGGGGGGG"  # taken, then handed back to wait (released)
AGAIN = "01HCAAAAAAAAAAAAAAAAAAAAAA"  # taken, handed back, taken again (the re-take is a PROGRESS row)
TAKEN = "workrunner: taken by the firm's workspace (medical-chronology-maintainer)"


def _cycle(task: str, released_at: str, retake: bool) -> list[dict[str, object]]:
    rows = [
        _submitted("2031-03-04T09:00:00Z", task),
        _m("2031-03-04T09:00:30Z", "KIND_HELD", job_id=task, state="submitted", reason=KEY_NEW),
        _m("2031-03-04T09:10:00Z", "RUNNING", job_id=task, state="running", reason=TAKEN),
        _m("2031-03-04T09:20:00Z", "PROGRESS", job_id=task, state="running", reason=TAKEN, cents=40),
        _m(released_at, "RELEASED", job_id=task, state="submitted", prev_state="running", reason=KEY_NEW),
    ]
    if retake:
        rows.append(_m("2031-03-04T11:58:00Z", "PROGRESS", job_id=task, state="running", reason=TAKEN))
    return rows


def test_a_task_handed_back_waits_like_any_noted_task(tmp_path: Path) -> None:
    """FALSIFIER: skip RELEASED and the task's newest row is the take, so it is offered at once as an open
    take; read it as SUBMITTED and it waits QUEUED_MINUTES like any noted task."""
    old = _cycle(GIVEN, "2031-03-04T10:00:00Z", retake=False)
    fresh = _cycle(GIVEN, "2031-03-04T11:59:00Z", retake=False)
    assert _candidates(tmp_path, old, ["medical_chronology"]).splitlines() == [_line(GIVEN, "medical_chronology")]
    assert _candidates(tmp_path, fresh, ["medical_chronology"]) == ""


def test_a_task_taken_again_after_a_release_is_the_workspaces(tmp_path: Path) -> None:
    """The take after a release is a PROGRESS row (no second "Is building" on the firm's feed): read as the
    workspace's RUNNING take, offered as an open take whatever its age, like the first one."""
    rows = _cycle(AGAIN, "2031-03-04T11:57:00Z", retake=True)
    assert _candidates(tmp_path, rows, ["medical_chronology"]).splitlines() == [_line(AGAIN, "medical_chronology")]


# -- the claim ------------------------------------------------------------------------------------------------


def _claim(home: Path, *args: str, now: int, boot: str = "boot-a", free: str = "99999") -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "OPS_FINISHER_NOW": str(now),
        "OPS_FINISHER_FREE_MB": free,
        "OPS_FINISHER_BOOT_ID": boot,
        "OPS_FINISHER_LAUNCH": "true",
    }
    argv = [str(BIN / "ops-coordinator-take"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def _record(home: Path, task: str) -> dict[str, object]:
    return json.loads((home / "finisher" / "claims" / f"{task}.json").read_text())


def test_one_chronology_claim_per_workspace_and_document_kinds_are_not_held_back(tmp_path: Path) -> None:
    t = 1_000_000
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 1).split() == [
        "WAIT",
        UPD,
        "chronology",
        NEW,
    ]
    assert not (tmp_path / "finisher" / "claims" / f"{UPD}.json").exists()  # nothing claimed for it
    assert _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t + 2).split()[0] == "STARTED"
    # A continuing chronology still holds the workspace's one place.
    _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_3_of_9", now=t + 3)
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 4).split()[0] == "WAIT"
    # Once it is over, the second goes.
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 5)
    _claim(tmp_path, "end", NEW, "1", "done", "delivered", now=t + 6)
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 7).split()[0] == "STARTED"


def test_a_continue_counts_no_attempt_mails_nothing_and_is_taken_again(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    assert _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_3_of_9", now=t + 100).split() == [
        "ENDED",
        NEW,
        "continue",
        "continue:batches_3_of_9",
    ]
    assert _claim(tmp_path, "report", now=t + 101) == ""  # nobody is mailed
    out = _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 600)
    assert out.split()[:4] == ["STARTED", NEW, "attempt", "1"]  # the same attempt, not attempt 2
    assert _record(tmp_path, NEW)["state"] == "running"
    # Progress each time: never held, however many continues.
    for i, mark in enumerate(["batches_5_of_9", "batches_7_of_9", "batches_8_of_9"]):
        _claim(tmp_path, "end", NEW, "1", "continue", f"continue:{mark}", now=t + 1000 + i * 10)
        assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 1001 + i * 10).startswith(
            "STARTED"
        )
    assert _record(tmp_path, NEW)["attempt"] == 1


def test_the_same_progress_three_times_running_is_held_and_mailed_once(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    for i in range(2):
        assert _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_4_of_9", now=t + 10 + i * 900).split()[
            2
        ] == ("continue")
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 15 + i * 900)
    out = _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_4_of_9", now=t + 1810)
    assert out.split() == ["ENDED", NEW, "held", "workrunner_no_progress"]
    assert _claim(tmp_path, "report", now=t + 1811).split() == [
        "HELD",
        NEW,
        "medical_chronology",
        "1",
        "workrunner_no_progress",
    ]
    _claim(tmp_path, "ack", NEW, now=t + 1812)
    assert _claim(tmp_path, "report", now=t + 1813) == ""
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 1814).split()[0] == "HELD"


def test_the_same_progress_is_held_only_once_it_has_lasted_thirty_minutes_not_for_a_count_of_passes(
    tmp_path: Path,
) -> None:
    """FALSIFIER: count the stalls in passes, every 2 minutes since 2026-12-15, and a seat restart of a few
    minutes holds a moving request for SMD (workrunner_no_progress); 30 minutes is three passes of the old
    every-10-minutes tick."""
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    at = t + 10
    for _ in range(4):  # four identical endings, 2 minutes apart: within 6 minutes, never held
        assert _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_4_of_9", now=at).split()[2] == "continue"
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at + 5)
        at += 120
    assert at - 120 - (t + 10) <= 360
    # The same marker still, 30 minutes after it was first reported: held.
    out = _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_4_of_9", now=t + 10 + 1800)
    assert out.split() == ["ENDED", NEW, "held", "workrunner_no_progress"]
    # Progress resets the clock: a new marker after a long run of the old one is not held.
    other = "01HDYYYYYYYYYYYYYYYYYYYYYY"
    _claim(tmp_path, "start", other, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", other, "1", "continue", "continue:batches_1_of_9", now=t + 1)
    _claim(tmp_path, "start", other, "medical_chronology", "workrunner", now=t + 2)
    for i, mark in enumerate(["batches_2_of_9", "batches_2_of_9", "batches_2_of_9"]):
        got = _claim(tmp_path, "end", other, "1", "continue", f"continue:{mark}", now=t + 1900 + i * 60)
        assert got.split()[2] == "continue"
        _claim(tmp_path, "start", other, "medical_chronology", "workrunner", now=t + 1901 + i * 60)


def test_an_ordinary_failure_keeps_two_attempts(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "held", "workrunner_could_not", now=t + 10)
    assert _claim(tmp_path, "report", now=t + 11).split()[-1] == "workrunner_could_not"
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 12).split()[0] == "HELD"


def test_a_restart_before_any_filing_resumes_the_same_attempt_and_is_never_stale(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t, boot="boot-a")
    # The same boot and inside the wall: its run is alive.
    assert (
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 60, boot="boot-a").split()[0]
        == "BUSY"
    )
    # The Machine restarted: the run is gone and nothing was filed. Past the wall and grace, report leaves it.
    late = t + 25200 + 2190 + 1
    assert _claim(tmp_path, "report", now=late, boot="boot-b") == ""
    assert _record(tmp_path, NEW)["state"] == "running"
    out = _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=late + 1, boot="boot-b")
    assert out.split() == ["STARTED", NEW, "attempt", "1", "(resume)"]
    assert _record(tmp_path, NEW)["boot"] == "boot-b"


def test_a_restart_after_a_filing_began_is_not_resumed(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t, boot="boot-a")
    filed = tmp_path / "workrunner" / NEW / "filed.json"
    filed.parent.mkdir(parents=True)
    filed.write_text("{}")
    assert (
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 60, boot="boot-b").split()[0]
        == "BUSY"
    )
    late = t + 25200 + 2190 + 1
    assert _claim(tmp_path, "report", now=late, boot="boot-b").split()[-1] == "workrunner_claim_stale"


def test_a_document_task_a_restart_cut_short_resumes_at_once_and_is_never_stale(tmp_path: Path) -> None:
    """The 12-09 miss: a discovery response whose run a restart killed sat "running" to its wall, was ended
    workrunner_claim_stale and finished by hand. Every kind resumes now, as a chronology does."""
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot="boot-a")
    # Past the wall and grace on the new boot, report leaves it for start.
    late = t + 25200 + 2190 + 1
    assert _claim(tmp_path, "report", now=late, boot="boot-b") == ""
    out = _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=late + 1, boot="boot-b")
    assert out.split() == ["STARTED", DRAFT, "attempt", "1", "(resume)"]
    assert _record(tmp_path, DRAFT)["resumes"] == 1


def test_a_document_task_resumes_on_the_first_tick_after_a_restart_not_at_its_wall(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot="boot-a")
    out = _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t + 60, boot="boot-b")
    assert out.split() == ["STARTED", DRAFT, "attempt", "1", "(resume)"]


def test_a_document_task_with_a_filing_begun_is_not_resumed(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot="boot-a")
    filed = tmp_path / "workrunner" / DRAFT / "finish-filed.json"
    filed.parent.mkdir(parents=True)
    filed.write_text("{}")
    assert (
        _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t + 60, boot="boot-b").split()[0]
        == "BUSY"
    )
    late = t + 25200 + 2190 + 1
    assert _claim(tmp_path, "report", now=late, boot="boot-b").split()[-1] == "workrunner_claim_stale"


@pytest.mark.parametrize("kind", ["revise_mediation_brief", "records", "litigation_status", "as_asked"])
def test_kinds_the_fix_was_not_built_from_resume_the_same_way(tmp_path: Path, kind: str) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, kind, "workrunner", now=t, boot="boot-a")
    out = _claim(tmp_path, "start", DRAFT, kind, "workrunner", now=t + 60, boot="boot-b")
    assert out.split() == ["STARTED", DRAFT, "attempt", "1", "(resume)"]


def test_resumes_are_capped_then_the_attempt_cap_ends_it(tmp_path: Path) -> None:
    """A run that keeps taking the Machine down cannot resume forever: three resumes per attempt, then it is a
    lost run (the next attempt at its wall), and after the last attempt it is held."""
    wall = 25200 + 2190
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot="boot-0")
    for n in (1, 2, 3):
        t += 60
        out = _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot=f"boot-{n}")
        assert out.split() == ["STARTED", DRAFT, "attempt", "1", "(resume)"]
    # The fourth restart: no resume left. Inside the wall it is busy, and report does not spare it.
    t += 60
    assert (
        _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot="boot-4").split()[0] == "BUSY"
    )
    out = _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t + wall + 1, boot="boot-4")
    assert out.split() == ["STARTED", DRAFT, "attempt", "2"]
    assert _record(tmp_path, DRAFT).get("resumes") is None  # a new attempt starts its own count
    t += wall + 1
    for n in (5, 6, 7):
        t += 60
        out = _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t, boot=f"boot-{n}")
        assert out.split() == ["STARTED", DRAFT, "attempt", "2", "(resume)"]
    late = t + wall + 1
    assert _claim(tmp_path, "report", now=late, boot="boot-8").split()[-1] == "workrunner_claim_stale"
    assert (
        _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=late + 1, boot="boot-8").split()[0]
        == "HELD"
    )


# -- the run and the tick ---------------------------------------------------------------------------------------


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _checkout_on_main(repo: Path, fake: Path) -> None:
    """A checkout the run can bring to main (its pull lands) and that holds the kind check."""
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "document_deliverables" / "support" / "worker_cli.py").write_text("no_subscription\n")


def test_the_run_reads_continue_from_the_drivers_last_line(tmp_path: Path) -> None:
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir()
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        f"#!/bin/sh\ncase \"$*\" in *--check-kind*) exit 0 ;; esac\necho 'WORKRUNNER_END {NEW} continue:batches_12_of_35 not_read=0'\nexit 1\n",
    )
    _exe(fake / "ops-coordinator-take", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _checkout_on_main(repo, fake)
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    subprocess.run([str(BIN / "ops-coordinator-run"), NEW, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test
    assert (tmp_path / "claim.log").read_text().split() == ["end", NEW, "1", "continue", "continue:batches_12_of_35"]


def test_a_chronology_held_for_no_progress_is_mailed_as_a_chronology(tmp_path: Path) -> None:
    tick = tmp_path / "bin" / "ops-coordinator-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-coordinator-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")  # the tick runs itself under it
    shutil.copy(BIN / "ops-bounded", tick.parent / "ops-bounded")  # and every call it waits on under this
    _exe(
        tmp_path / "bin" / "ops-triage", f'#!/bin/sh\necho "$2" > {tmp_path}/subject.txt\ncp "$3" {tmp_path}/mail.txt\n'
    )
    report = f"HELD {NEW} medical_chronology 1 workrunner_no_progress"
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'case "$*" in *"take report"*) echo "{report}" ;; esac\n',
    )
    home = tmp_path / "home"
    _exe(home / "bin" / "ss-env", "#!/bin/sh\nexit 0\n")
    spaces = {"workspaces": {"acme": {"app": "ops-acme", "seat_app": "hermes-acme",
                                      "workrunner": {"enabled_kinds": ["medical_chronology"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    assert (
        tmp_path / "subject.txt"
    ).read_text().strip() == f"[SMD Ops] Coordinator held: acme medical chronology {NEW[-8:]}"
    assert "three runs in a row" in (tmp_path / "mail.txt").read_text()


# -- waiting on SMD ---------------------------------------------------------------------------------------------

ALLOW = "waiting_allowance:2000_pages,300_left,0_approved"


def test_a_wait_on_smd_counts_no_attempt_is_listed_once_and_offered_again_hourly(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    assert _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t + 10).split() == ["ENDED", NEW, "waiting", ALLOW]
    listed = ["WAITING", NEW, "medical_chronology", "1", ALLOW, "0"]
    assert _claim(tmp_path, "report", now=t + 11).split() == listed
    assert _claim(tmp_path, "report", now=t + 12).split() == listed  # until the email is away
    _claim(tmp_path, "ack", NEW, now=t + 13)
    assert _claim(tmp_path, "report", now=t + 14) == ""
    # Not offered again inside the hour; the answer says when it is due.
    due = ["WAITING", NEW, ALLOW, str(t + 10 + 3600)]
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 600).split() == due
    out = _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 10 + 3600)
    assert out.split() == ["STARTED", NEW, "attempt", "1", "(waiting)"]
    # The same wait, other counts, many times: never mailed again, never held for no progress.
    for i in range(4):
        again = f"waiting_allowance:2000_pages,{290 - i}_left,0_approved"
        _claim(tmp_path, "end", NEW, "1", "waiting", again, now=t + 4000 + i * 4000)
        assert _claim(tmp_path, "report", now=t + 4001 + i * 4000) == ""
        nxt = _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 7700 + i * 4000)
        assert nxt.startswith("STARTED")
    assert _record(tmp_path, NEW)["attempt"] == 1


def test_another_code_is_mailed_and_any_other_ending_clears_the_wait(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t + 1)
    _claim(tmp_path, "ack", NEW, now=t + 2)
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 3601)
    _claim(tmp_path, "end", NEW, "1", "waiting", "needs_smd:example_needed", now=t + 3602)
    assert _claim(tmp_path, "report", now=t + 3603).split()[-2] == "needs_smd:example_needed"
    _claim(tmp_path, "ack", NEW, now=t + 3604)
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 7300)
    _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_2_of_9", now=t + 7301)  # the wait is over
    assert "mailed" not in _record(tmp_path, NEW) and "wait_code" not in _record(tmp_path, NEW)
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 7302)
    _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t + 7303)
    assert _claim(tmp_path, "report", now=t + 7304).split()[0] == "WAITING"  # a new wait: mailed again


def test_a_waiting_chronology_does_not_hold_a_second_one_back(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t + 1)
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 2).split()[0] == "STARTED"
    # While the second runs, the first, due again, waits its turn instead.
    turn = ["WAIT", NEW, "chronology", UPD]
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 3601).split() == turn


def test_a_waiting_reason_that_is_not_a_known_shape_is_refused(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "OPS_FINISHER_NOW": str(t + 1)}
    for bad in ("waiting_allowance:lots", "needs_smd:Example", "needs_firm:example_needed"):
        argv = [str(BIN / "ops-coordinator-take"), "end", NEW, "1", "waiting", bad]
        assert subprocess.run(argv, env=env, capture_output=True, text=True).returncode == 2  # noqa: S603 - the script under test
    assert _record(tmp_path, NEW)["state"] == "running"


def _run_with_line(tmp_path: Path, line: str) -> list[str]:
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir(parents=True)
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        f"#!/bin/sh\ncase \"$*\" in *--check-kind*) exit 0 ;; esac\necho '{line}'\nexit 1\n",
    )
    _exe(fake / "ops-coordinator-take", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _checkout_on_main(repo, fake)
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    subprocess.run([str(BIN / "ops-coordinator-run"), NEW, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test
    return (tmp_path / "claim.log").read_text().split()


def test_the_run_reads_both_waiting_endings(tmp_path: Path) -> None:
    allow = _run_with_line(tmp_path / "a", f"WORKRUNNER_END {NEW} {ALLOW} not_read=0")
    assert allow == ["end", NEW, "1", "waiting", ALLOW]
    smd = _run_with_line(tmp_path / "b", f"WORKRUNNER_END {NEW} needs_smd:no_new_records not_read=0")
    assert smd == ["end", NEW, "1", "waiting", "needs_smd:no_new_records"]


def _tick(tmp_path: Path, report: str) -> tuple[str, str, str]:
    """One tick against a workspace whose claim report prints ``report``: (subject, body, fly calls)."""
    tick = tmp_path / "bin" / "ops-coordinator-tick"
    tick.parent.mkdir(parents=True)
    shutil.copy(BIN / "ops-coordinator-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")  # the tick runs itself under it
    shutil.copy(BIN / "ops-bounded", tick.parent / "ops-bounded")  # and every call it waits on under this
    triage = f'#!/bin/sh\necho "$2" > {tmp_path}/subject.txt\ncp "$3" {tmp_path}/mail.txt\n'
    _exe(tmp_path / "bin" / "ops-triage", triage)
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        f'echo "$*" >> {tmp_path}/fly.log\n'
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'case "$*" in *"take report"*) echo "{report}" ;; esac\n',
    )
    home = tmp_path / "home"
    _exe(home / "bin" / "ss-env", "#!/bin/sh\nexit 0\n")
    spaces = {"workspaces": {"acme": {"app": "ops-acme", "seat_app": "hermes-acme",
                                      "workrunner": {"enabled_kinds": ["medical_chronology"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    return (
        (tmp_path / "subject.txt").read_text().strip(),
        (tmp_path / "mail.txt").read_text(),
        (tmp_path / "fly.log").read_text(),
    )


def test_a_wait_past_the_allowance_is_mailed_with_its_counts_and_what_clears_it(tmp_path: Path) -> None:
    subject, body, fly = _tick(tmp_path, f"WAITING {NEW} medical_chronology 1 {ALLOW}")
    assert subject == f"[SMD Ops] Coordinator waiting on SMD: acme medical chronology {NEW[-8:]}"
    assert "Pages it needs: 2000" in body and "Pages left in the cycle: 300" in body
    assert "Pages already approved: 0" in body
    assert f"python -m tasks.medchron.allowance approve {NEW}" in body
    assert "Nothing was sent to the firm" in body and "A task waiting on SMD" in body
    assert f"ops-coordinator-take ack {NEW}" in fly  # acknowledged, so it is not mailed again


def test_a_reminder_carries_the_waits_age_in_its_subject(tmp_path: Path) -> None:
    subject, body, _ = _tick(tmp_path, f"WAITING {NEW} medical_chronology 1 {ALLOW} 6")
    assert subject == f"[SMD Ops] Coordinator waiting on SMD: acme medical chronology {NEW[-8:]} (waiting 6 days)"
    assert "Still waiting after 6 days." in body


def test_a_wait_that_lasts_is_announced_again_every_three_days_with_its_age(tmp_path: Path) -> None:
    t, day = 1_000_000, 86400
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t + 10)
    _claim(tmp_path, "ack", NEW, now=t + 20)
    # Re-offered hourly and ending the same wait: nothing more until three days after the email.
    for hour in range(1, 72):
        at = t + 10 + hour * 3600
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at)
        _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=at + 5)
        assert _claim(tmp_path, "report", now=at + 6) == "", hour
    again = _claim(tmp_path, "report", now=t + 20 + 3 * day).split()
    assert again == ["WAITING", NEW, "medical_chronology", "1", ALLOW, "3"]
    _claim(tmp_path, "ack", NEW, now=t + 21 + 3 * day)
    assert _claim(tmp_path, "report", now=t + 22 + 3 * day) == ""
    assert _claim(tmp_path, "report", now=t + 21 + 6 * day).split()[-1] == "6"


def test_the_waiting_chronologies_and_the_oldest_are_counted(tmp_path: Path) -> None:
    t, day = 1_000_000, 86400
    assert _claim(tmp_path, "waiting", now=t).strip() == "WAITING_CHRONOLOGIES 0 oldest 0 days"
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "waiting", ALLOW, now=t)
    _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 2 * day)
    _claim(tmp_path, "end", UPD, "1", "waiting", "needs_smd:no_new_records", now=t + 2 * day)
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t)  # not a chronology
    assert _claim(tmp_path, "waiting", now=t + 10 * day).strip() == "WAITING_CHRONOLOGIES 2 oldest 10 days"


# -- an open take of any age ------------------------------------------------------------------------------------

OLD_TAKE = "01HCTTTTTTTTTTTTTTTTTTTTTT"


def _ulid_at(iso: str, tail: str) -> str:
    sys.path.insert(0, str(PICKUP))
    import candidates

    return candidates._ulid_floor(candidates._ts(iso))[:10] + tail[:16]


def test_an_open_take_is_found_whatever_its_age_with_its_kind_from_the_take_row(monkeypatch, tmp_path: Path) -> None:
    sys.path.insert(0, str(PICKUP))
    import candidates

    task = _ulid_at("2031-01-20T09:00:00Z", "T" * 16)  # 43 days before NOW: far outside the 8-day read
    rows = [
        _submitted("2031-01-20T09:00:01Z", task),
        _note("2031-01-20T09:01:00Z", task, "SUBMITTED", KEY_UPD),
        _note("2031-01-20T09:20:00Z", task, "RUNNING", "workrunner: taken by the firm's workspace "
              "(medical-chronology-maintainer.update_delivered)"),
        _note("2031-01-20T11:00:00Z", task, "RUNNING", "workrunner: waiting on page allowance approval: 2,000 pages"),
    ]  # fmt: skip
    ledger = [
        {"id": task, "state": "running", "reason": "workrunner: waiting on page allowance approval", "redo_of": None},
        {"id": OLD_TAKE, "state": "running", "reason": None, "redo_of": None},  # the old route's: not a take
    ]
    seen: dict[str, object] = {}

    def rows_since(slug: str, since: object) -> list[dict[str, object]]:
        seen["since"] = since
        return [r for r in rows if candidates._ts(r["ts"]) >= since]

    monkeypatch.setattr(candidates, "_seam_takes", lambda slug: candidates.open_takes(ledger))
    monkeypatch.setattr(candidates, "_seam_rows", rows_since)
    ws = {"workspaces": {"acme-law": {"app": "ops-acme-law", "seat_app": "hermes-acme-law",
                                      "workrunner": {"enabled_kinds": ["revise_medical_chronology"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(ws))
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert candidates.main(["--workspaces", str(tmp_path / "ws.json"), "--now", NOW]) == 0
    assert buf.getvalue().splitlines() == [_line(task, "revise_medical_chronology")]
    assert seen["since"] <= candidates.ulid_time(task)


def test_the_kind_comes_from_the_take_row_when_the_waiting_note_was_not_read(tmp_path: Path) -> None:
    rows = [
        _submitted("2031-03-04T10:00:00Z", NEW),
        _note("2031-03-04T10:20:00Z", NEW, "RUNNING", "workrunner: taken by the firm's workspace "
              "(medical-chronology-maintainer)"),
        _note("2031-03-04T11:00:00Z", NEW, "RUNNING", "workrunner: waiting on page allowance approval: 2,000 pages"),
    ]  # fmt: skip
    assert _candidates(tmp_path, rows, ["medical_chronology"]).splitlines() == [_line(NEW, "medical_chronology")]


def test_open_takes_and_the_read_window() -> None:
    sys.path.insert(0, str(PICKUP))
    from datetime import timedelta

    import candidates

    entries = [
        {"id": NEW, "state": "running", "reason": "workrunner: taken by the firm's workspace (x)", "redo_of": None},
        {"id": UPD, "state": "running", "reason": "workrunner: waiting on page allowance approval", "redo_of": None},
        {"id": REDO, "state": "running", "reason": "workrunner: taken", "redo_of": DONE},
        {"id": OLD, "state": "running", "reason": None, "redo_of": None},
        {"id": HELD, "state": "held", "reason": "workrunner: x", "redo_of": None},
    ]
    assert candidates.open_takes(entries) == sorted([NEW, UPD])
    now = candidates._ts(NOW)
    # No open take: the window is what it always was.
    assert candidates.read_since(now, []) == now - timedelta(hours=candidates.QUEUED_WINDOW_HOURS)
    old = _ulid_at("2030-12-01T00:00:00Z", "A" * 16)
    assert candidates.read_since(now, [old]) < candidates.ulid_time(old)


# -- an abandoned claim, and the usage limit ---------------------------------------------------------------------


def test_a_continue_claim_survives_hours_of_unread_ticks_and_a_full_disk_then_resumes(tmp_path: Path) -> None:
    """A seat the tick cannot read calls no `orphans`, so all that touches the claim is `report` each tick;
    a full disk answers SKIP. Neither ends nor ages it: three hours later it resumes, same attempt."""
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_3_of_9", now=t + 10)
    before = _record(tmp_path, NEW)
    for tick in range(1, 19):  # three hours of ten-minute ticks
        at = t + 10 + tick * 600
        assert _claim(tmp_path, "report", now=at) == ""
        if tick % 2:  # every other tick the seat was read and the task offered, but the disk was full
            assert (
                _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at, free="100").split()[0]
                == "SKIP"
            )
        # A second chronology is told to wait its turn; that changes nothing either.
        assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=at).split()[0] == "WAIT"
    assert _record(tmp_path, NEW) == before
    out = _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 10 + 19 * 600)
    assert out.split() == ["STARTED", NEW, "attempt", "1", "(continue)"]


def test_an_orphaned_chronology_is_mailed_once_and_frees_the_workspaces_place(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_3_of_9", now=t + 10)
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 11).split()[0] == "WAIT"
    assert _claim(tmp_path, "orphans", now=t + 12).split() == ["ORPHANED", NEW]  # the seat offers nothing now
    assert _claim(tmp_path, "report", now=t + 13).split() == [
        "HELD",
        NEW,
        "medical_chronology",
        "1",
        "workrunner_claim_stale",
    ]
    _claim(tmp_path, "ack", NEW, now=t + 14)
    assert _claim(tmp_path, "report", now=t + 15) == ""  # mailed once
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 16).split()[0] == "STARTED"


def test_the_tick_ends_a_continue_claim_the_seat_no_longer_offers_at_once(tmp_path: Path) -> None:
    t = 1_000_000
    for task, kind in ((NEW, "revise_medical_chronology"), (UPD, "memo")):
        _claim(tmp_path, "start", task, kind, "workrunner", now=t)
        _claim(tmp_path, "end", task, "1", "continue", "continue:batches_1_of_9", now=t + 1)
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t)  # running: never touched here
    assert _claim(tmp_path, "orphans", UPD, now=t + 2).split() == ["ORPHANED", NEW]
    assert _record(tmp_path, NEW)["state"] == "held" and _record(tmp_path, NEW)["reason"] == "workrunner_claim_stale"
    assert _record(tmp_path, UPD)["state"] == "continue"
    assert _record(tmp_path, DRAFT)["state"] == "running"


def _tick_calls(tmp_path: Path, candidates_out: str) -> str:
    """The fly commands one tick sends, the candidates printing ``candidates_out``."""
    tick = tmp_path / "bin" / "ops-coordinator-tick"
    tick.parent.mkdir(parents=True)
    shutil.copy(BIN / "ops-coordinator-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")  # the tick runs itself under it
    shutil.copy(BIN / "ops-bounded", tick.parent / "ops-bounded")  # and every call it waits on under this
    _exe(tmp_path / "bin" / "ops-triage", "#!/bin/sh\nexit 0\n")
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        f'echo "$*" >> {tmp_path}/fly.log\n'
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        'case "$*" in *"echo finisher-awake"*) echo finisher-awake ;; esac\n',
    )
    home = tmp_path / "home"
    _exe(home / "bin" / "ss-env", f"#!/bin/sh\nprintf '{candidates_out}'\n")
    spaces = {"workspaces": {"acme": {"app": "ops-acme", "seat_app": "hermes-acme",
                                      "workrunner": {"enabled_kinds": ["medical_chronology"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    return (tmp_path / "fly.log").read_text()


def test_the_tick_passes_the_offered_tasks_and_skips_a_seat_it_could_not_read(tmp_path: Path) -> None:
    offered = _tick_calls(tmp_path / "a", f"CAND\\tacme\\tops-acme\\t{UPD}\\tmedical_chronology\\tworkrunner_queued\\n")
    assert f"ops-coordinator-take orphans {UPD}" in offered
    unread = _tick_calls(tmp_path / "b", "UNREAD\\tacme\\tRuntimeError\\n")
    assert "ops-coordinator-take orphans" not in unread  # an unread seat offers nothing: no claim is ended for it


WAIT_USAGE = "waiting_usage:batch_3_of_9"


def test_a_usage_limit_waits_half_an_hour_is_mailed_only_after_three_hours_and_once(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    assert _claim(tmp_path, "end", NEW, "1", "waiting", WAIT_USAGE, now=t).split()[2] == "waiting"
    assert _claim(tmp_path, "report", now=t + 1) == ""  # never mailed on the first one
    assert _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t + 1799).split() == [
        "WAITING",
        NEW,
        WAIT_USAGE,
        str(t + 1800),
    ]
    at = t
    for _ in range(5):  # the same marker every half hour for two and a half hours: nothing mailed
        at += 1800
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at)
        _claim(tmp_path, "end", NEW, "1", "waiting", WAIT_USAGE, now=at)
        assert _claim(tmp_path, "report", now=at) == ""
    at += 1800  # three hours on the same marker
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at)
    _claim(tmp_path, "end", NEW, "1", "waiting", WAIT_USAGE, now=at)
    assert _claim(tmp_path, "report", now=at).split() == ["WAITING", NEW, "medical_chronology", "1", WAIT_USAGE, "0"]
    _claim(tmp_path, "ack", NEW, now=at)
    assert _claim(tmp_path, "report", now=at + 4 * 86400) == ""  # one email, no reminders
    assert _claim(tmp_path, "waiting", now=at).strip() == "WAITING_CHRONOLOGIES 0 oldest 0 days"  # not on SMD


def test_a_usage_limit_with_a_moving_marker_is_not_mailed_and_never_counts_as_no_progress(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    at = t
    for i in range(8):  # four hours of usage waits, the marker moving each time
        _claim(tmp_path, "end", NEW, "1", "waiting", f"waiting_usage:batch_{i}_of_9", now=at)
        assert _claim(tmp_path, "report", now=at) == ""
        at += 1800
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at)
    # The same continue marker around usage waits: a usage limit is not a run that got nowhere.
    for _ in range(3):
        _claim(tmp_path, "end", NEW, "1", "continue", "continue:batches_4_of_9", now=at)
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at + 1)
        _claim(tmp_path, "end", NEW, "1", "waiting", WAIT_USAGE, now=at + 2)
        at += 1802
        _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=at)
    assert _record(tmp_path, NEW)["state"] == "running"


def test_the_run_reads_the_usage_wait_and_the_tick_mails_it_as_a_usage_limit(tmp_path: Path) -> None:
    assert _run_with_line(tmp_path / "a", f"WORKRUNNER_END {NEW} {WAIT_USAGE} not_read=0") == [
        "end", NEW, "1", "waiting", WAIT_USAGE
    ]  # fmt: skip
    subject, body, _ = _tick(tmp_path / "b", f"WAITING {NEW} medical_chronology 1 {WAIT_USAGE} 0")
    assert subject == f"[SMD Ops] Coordinator waiting on SMD: acme medical chronology {NEW[-8:]} usage limit"
    assert "usage limit for 3 hours" in body and "sent once" in body


# -- document tasks with the same endings -------------------------------------------------------------------------

DOC_KINDS = ["discovery_response", "mediation_brief", "memo", "revise_discovery_response", "revise_memo"]


def test_document_tasks_are_never_held_back_by_or_counted_as_the_chronology(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", NEW, "medical_chronology", "workrunner", now=t)
    for i, kind in enumerate(DOC_KINDS):
        task = f"01HD{str(i) * 22}"
        assert _claim(tmp_path, "start", task, kind, "workrunner", now=t + 1).split()[0] == "STARTED", kind
        _claim(tmp_path, "end", task, "1", "continue", "continue:draft_2", now=t + 2)
    # The chronology over, a second one is not held back by five document claims between runs.
    _claim(tmp_path, "end", NEW, "1", "done", "delivered", now=t + 3)
    assert _claim(tmp_path, "start", UPD, "revise_medical_chronology", "workrunner", now=t + 4).split()[0] == "STARTED"


def test_a_document_tasks_continue_and_usage_wait_count_no_attempt_and_come_back(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "memo", "workrunner", now=t)
    _claim(tmp_path, "end", DRAFT, "1", "continue", "continue:draft_2", now=t + 10)
    assert _claim(tmp_path, "report", now=t + 11) == ""
    assert _claim(tmp_path, "start", DRAFT, "memo", "workrunner", now=t + 600).split()[:4] == [
        "STARTED",
        DRAFT,
        "attempt",
        "1",
    ]
    _claim(tmp_path, "end", DRAFT, "1", "waiting", "waiting_usage:draft_2", now=t + 700)
    assert _claim(tmp_path, "report", now=t + 701) == ""
    assert _claim(tmp_path, "start", DRAFT, "memo", "workrunner", now=t + 700 + 1799).split()[0] == "WAITING"
    assert _claim(tmp_path, "start", DRAFT, "memo", "workrunner", now=t + 700 + 1800).split()[:4] == [
        "STARTED",
        DRAFT,
        "attempt",
        "1",
    ]
    assert _record(tmp_path, DRAFT)["attempt"] == 1


def test_a_document_tasks_stale_continue_and_no_progress_are_held_the_same_way(tmp_path: Path) -> None:
    t = 1_000_000
    _claim(tmp_path, "start", DRAFT, "discovery_response", "workrunner", now=t)
    _claim(tmp_path, "end", DRAFT, "1", "continue", "continue:draft_1", now=t)
    assert _claim(tmp_path, "report", now=t + 3 * 3600) == ""  # never for its age
    assert _claim(tmp_path, "orphans", now=t + 3 * 3600 + 1).split() == ["ORPHANED", DRAFT]
    assert _claim(tmp_path, "report", now=t + 3 * 3600 + 2).split() == [
        "HELD",
        DRAFT,
        "discovery_response",
        "1",
        "workrunner_claim_stale",
    ]
    other = "01HDZZZZZZZZZZZZZZZZZZZZZZ"
    _claim(tmp_path, "start", other, "mediation_brief", "workrunner", now=t)
    for i in range(2):
        _claim(tmp_path, "end", other, "1", "continue", "continue:draft_1", now=t + i * 900 + 1)
        _claim(tmp_path, "start", other, "mediation_brief", "workrunner", now=t + i * 900 + 2)
    assert _claim(tmp_path, "end", other, "1", "continue", "continue:draft_1", now=t + 1801).split() == [
        "ENDED",
        other,
        "held",
        "workrunner_no_progress",
    ]


def test_a_document_tasks_usage_mail_names_a_drafting_task(tmp_path: Path) -> None:
    subject, _, _ = _tick(tmp_path, f"WAITING {DRAFT} memo 1 waiting_usage:draft_2 0")
    assert subject == f"[SMD Ops] Coordinator waiting on SMD: acme drafting task {DRAFT[-8:]} usage limit"


def test_a_document_tasks_existing_endings_and_emails_are_unchanged(tmp_path: Path) -> None:
    """The claim records, answers and emails a document task had before the chronology work, as they were."""
    t = 1_000_000
    home = tmp_path / "claims"
    _claim(home, "start", DRAFT, "discovery_response", "workrunner", now=t)
    assert _claim(home, "end", DRAFT, "1", "done", "delivered", now=t + 5).strip() == f"ENDED {DRAFT} done delivered"
    rec = _record(home, DRAFT)
    assert rec == {"job": DRAFT, "kind": "discovery_response", "mode": "workrunner", "attempt": 1, "started_at": t,
                   "boot": "boot-a", "state": "done", "reason": "delivered", "ended_at": t + 5, "reported": False}  # fmt: skip
    other = "01HDYYYYYYYYYYYYYYYYYYYYYY"
    _claim(home, "start", other, "memo", "workrunner", now=t)
    _claim(home, "end", other, "1", "asked", "asked_firm:example_needed", now=t + 1)
    assert _claim(home, "start", other, "memo", "workrunner", now=t + 2).split() == [
        "ASKED", other, "asked_firm:example_needed", str(t + 1 + 3600)
    ]  # fmt: skip
    subject, body, _ = _tick(tmp_path / "tick", f"HELD {DRAFT} discovery_response 1 workrunner_could_not")
    assert subject == f"[SMD Ops] Coordinator held: acme drafting task {DRAFT[-8:]}"
    assert body == (
        "The Coordinator could not finish a drafting task on the acme workspace, so it is SMD's to finish by hand.\n\n"
        f"Task: {DRAFT} (ref {DRAFT[-8:]})\nKind: discovery_response\nAttempts: 1 of 2 (it is not tried again)\n"
        "Why it held: workrunner_could_not\n\nRead the claim and its log on the workspace, then follow\n"
        'docs/runbooks/operator/finisher.md, "A held claim", for this reason.\n'
    )


def test_a_wait_for_an_answer_from_smd_names_its_code(tmp_path: Path) -> None:
    subject, body, _ = _tick(tmp_path, f"WAITING {NEW} medical_chronology 1 needs_smd:named_file_not_read")
    assert subject.startswith("[SMD Ops] Coordinator waiting on SMD: acme medical chronology")
    assert "only SMD can give: named_file_not_read" in body
