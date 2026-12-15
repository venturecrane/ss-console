"""A hand-over row on the workspace: one claim at a time beside the document kinds, never ahead of a recipe job
that is live or waiting on a usage limit, carried by its own driver under its own wall, and a could-not
ending is over (docs/plans/job-runner/workspace-handoff.md, sections 3 and 5)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[2] / "bin"
RECIPE = "01HRRRRRRRRRRRRRRRRRRRRRRR"
ROW = "01HHHHHHHHHHHHHHHHHHHHHHHH"


def _claim(home: Path, *args: str, now: int) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "OPS_FINISHER_NOW": str(now),
        "OPS_FINISHER_FREE_MB": "99999",
        "OPS_FINISHER_BOOT_ID": "boot-a",
        "OPS_FINISHER_LAUNCH": "true",
    }
    argv = [str(BIN / "ops-finisher-claim"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_a_hand_over_waits_while_a_recipe_document_job_is_live(tmp_path: Path) -> None:
    """FALSIFIER: drop the documents group and the hand-over takes an account from a job the firm ordered."""
    t = 1_000_000
    assert _claim(tmp_path, "start", RECIPE, "discovery_response", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 1).split() == [
        "WAIT",
        ROW,
        "documents",
        RECIPE,
    ]
    _claim(tmp_path, "end", RECIPE, "1", "done", "delivered", now=t + 2)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 3).split()[0] == "STARTED"


def test_a_hand_over_waits_while_a_recipe_job_waits_on_a_usage_limit_but_not_on_smd(tmp_path: Path) -> None:
    t = 2_000_000
    _claim(tmp_path, "start", RECIPE, "revise_memo", "workrunner", now=t)
    _claim(tmp_path, "end", RECIPE, "1", "waiting", "waiting_usage:draft", now=t + 1)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 2).split()[:3] == ["WAIT", ROW, "documents"]
    # A wait on SMD can last days: it holds nothing back.
    _claim(tmp_path, "start", RECIPE, "revise_memo", "workrunner", now=t + 4000)
    _claim(tmp_path, "end", RECIPE, "1", "waiting", "needs_smd:workrunner_checkout_stuck", now=t + 4001)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 4002).split()[0] == "STARTED"


def test_a_chronology_runs_beside_a_hand_over(tmp_path: Path) -> None:
    t = 3_000_000
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", RECIPE, "medical_chronology", "workrunner", now=t + 1).split()[0] == "STARTED"


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _run(tmp: Path, kind: str, end: str, retries: str = "FINAL", **extra: str) -> tuple[str, str]:
    """ops-workrunner-run on one claim of ``kind`` whose driver prints ``end``: (the driver's argv, the claim's end)."""
    home, repo, fake = tmp / "home", tmp / "repo", tmp / "bin"
    (home / "finisher" / "claims").mkdir(parents=True, exist_ok=True)
    (home / "finisher" / "claims" / f"{ROW}.json").write_text(json.dumps({"job": ROW, "kind": kind}))
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python",
        "#!/bin/sh\n"
        'case "$*" in *--check-kind*) exit 0 ;; -c*) echo 3600; exit 0 ;; esac\n'
        f'echo "$*" > {tmp}/driver\necho "WORKRUNNER_END {ROW} {end}"\n',
    )
    claim = f'#!/bin/sh\n[ "$1" = retries ] && {{ echo "{retries} $2"; exit 0; }}\necho "$@" >> {tmp}/claim.log\n'
    _exe(fake / "ops-finisher-claim", claim)
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "workrunner_adapters" / "lane_python.py", "")
    (repo / "operator" / "workrunner_adapters" / "worker_cli.py").write_text("no_subscription\n")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
        **extra,
    }
    subprocess.run([str(BIN / "ops-workrunner-run"), ROW, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test
    return (tmp / "driver").read_text(), (tmp / "claim.log").read_text().strip()


def test_a_hand_over_runs_its_own_driver_and_a_could_not_ending_is_over(tmp_path: Path) -> None:
    driver, ended = _run(tmp_path, "as_asked", "could_not:check_blocked")
    assert driver.startswith("-m workrunner_adapters.handover_job " + ROW)
    assert ended == f"end {ROW} 1 done could_not:check_blocked"


def _tasks(tmp: Path) -> list[Path]:
    return sorted((tmp / "home" / "inbox").glob("*")) if (tmp / "home" / "inbox").exists() else []


def test_a_could_not_hand_over_leaves_one_hand_work_task_however_often_it_ends(tmp_path: Path) -> None:
    """The task is in the form ops-start claims, names ids and the code, and is left once: not again on a
    repeat, nor after a session took it (ops-start renames the file)."""
    run_home = tmp_path / "home" / "workrunner" / ROW
    (run_home / "inputs" / "request").mkdir(parents=True)
    (run_home / "inputs" / "request" / "request.txt").write_text("Please send the invented sentence.\n")
    (run_home / "matter").write_text("M-7; $(touch /tmp/x)\nsecond line")
    _run(tmp_path, "as_asked", "could_not:work_not_finished")
    (task,) = _tasks(tmp_path)
    assert re.fullmatch(rf"pending-[0-9]{{8}}T[0-9]{{6}}-{ROW}\.md", task.name)
    text = task.read_text()
    for said in (
        f"Hand-over row: {ROW}",
        "Matter: M-7 touch tmpx",
        "could_not:work_not_finished",
        str(run_home),
        "First check whether the request is already answered",
    ):
        assert said in text, said
    assert "invented sentence" not in text and "second line" not in text
    _, ended = _run(tmp_path, "as_asked", "could_not:work_not_finished")
    assert _tasks(tmp_path) == [task]
    assert ended.splitlines() == [f"end {ROW} 1 done could_not:work_not_finished"] * 2
    taken = task.rename(task.with_name("task-20310304T100000-42.md"))
    _run(tmp_path, "as_asked", "could_not:check_blocked")
    assert _tasks(tmp_path) == [taken]


def test_an_ownerless_row_given_the_hand_work_path_gets_one_inbox_task_and_nothing_runs(tmp_path: Path) -> None:
    """The seat gave an owed row with no owner the hand-work path (owed_owner.py): the tick's ``--hand-work`` call
    leaves one inbox task for the hand process, once, and runs no claim, no seat call and no driver."""
    home = tmp_path / "home"
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_BIN": str(tmp_path / "nobin")}
    argv = [str(BIN / "ops-workrunner-run"), "--hand-work", ROW, "owed_no_owner:a_stop_never_seen"]
    first = subprocess.run(argv, env=env, capture_output=True, text=True, check=True, timeout=25).stdout  # noqa: S603 - the script under test
    (task,) = _tasks(tmp_path)
    assert first.strip() == f"HANDWORK {ROW} left" and "owed_no_owner:a_stop_never_seen" in task.read_text()
    again = subprocess.run(argv, env=env, capture_output=True, text=True, check=True, timeout=25).stdout  # noqa: S603 - the script under test
    assert again.strip() == f"HANDWORK {ROW} kept" and _tasks(tmp_path) == [task]
    assert not (tmp_path / "driver").exists() and not (tmp_path / "claim.log").exists()


def test_the_candidates_name_each_hand_work_row_once_as_its_codes() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("candidates", BIN.parent / "finisher" / "candidates.py")
    assert spec is not None and spec.loader is not None
    cands = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cands)
    owed = [
        {"id": ROW, "taker": "hand_work", "kind": "drafting_refused", "refusal_code": "a stop; never seen",
         "created_at": "2031-03-04T10:00:00.000Z"},
        {"id": RECIPE, "taker": "workspace", "kind": "drafting_refused", "created_at": "2031-03-04T09:00:00.000Z"},
        {"id": "not-an-id", "taker": "hand_work"},
    ]  # fmt: skip
    assert cands.hand_work(owed) == [(ROW, "owed_no_owner:a_stop__never_seen")]


def test_a_reply_whose_outcome_is_unknown_leaves_no_task_beside_the_seats_page(tmp_path: Path) -> None:
    """ONE prompt for a reply that may already have gone (#4658 review): the seat's page, which begins "check the
    mailbox first". A hand-work task beside it would prompt a second answer. FALSIFIER: leave the task too."""
    _, ended = _run(tmp_path, "as_asked", "could_not:reply_outcome_unknown")
    assert _tasks(tmp_path) == []
    assert ended == f"end {ROW} 1 done could_not:reply_outcome_unknown"


def test_a_recipe_job_ended_as_hand_work_leaves_the_same_task_naming_its_order(tmp_path: Path) -> None:
    """A discovery set whose form alone could not be filled (no served copy stocked) ends could_not with its order
    kept as codes beside it (seat_order.hand_work): the same one task, naming the matter and the order file. A
    recipe job's could_not with no order kept (litigation's list allowance) leaves none (below). FALSIFIER: the
    old guard, as_asked alone, leaves no task and the job waits on nobody."""
    run_home = tmp_path / "home" / "workrunner" / ROW
    run_home.mkdir(parents=True)
    (run_home / "matter").write_text("M-9")
    (run_home / "hand-work.order.json").write_text(json.dumps({"matter": "M-9", "parties": [], "lines": []}))
    _, ended = _run(tmp_path, "discovery_set", "could_not:form_not_stocked")
    assert ended == f"end {ROW} 1 done could_not:form_not_stocked"
    (task,) = _tasks(tmp_path)
    text = task.read_text()
    for said in ("Matter: M-9", "could_not:form_not_stocked", f"{run_home}/hand-work.order.json"):
        assert said in text, said
    _run(tmp_path, "discovery_set", "could_not:form_not_stocked")
    assert _tasks(tmp_path) == [task]


def test_a_hand_over_with_no_settled_matter_still_leaves_its_task(tmp_path: Path) -> None:
    _run(tmp_path, "as_asked", "could_not:matter_not_settled")
    (task,) = _tasks(tmp_path)
    assert "Matter: not settled" in task.read_text()


@pytest.mark.parametrize(
    ("kind", "end", "claim"),
    [
        ("as_asked", "could_not_end:read_timed_out", "held workrunner_could_not_end:read_timed_out"),
        ("as_asked", "could_not_release:read_timed_out", "held workrunner_could_not_release:read_timed_out"),
        ("as_asked", "handover_end_refused", "held workrunner_handover_end_refused"),
        ("as_asked", "delivered", "done delivered"),
        ("as_asked", "continue:read", "continue continue:read"),
        ("litigation_status", "could_not:list_allowance", "done could_not:list_allowance"),
    ],
)
def test_no_other_ending_leaves_a_task(tmp_path: Path, kind: str, end: str, claim: str) -> None:
    """FALSIFIER: match could_not without its colon and the two held endings leave a task for a row the seat
    still shows as running."""
    _, ended = _run(tmp_path, kind, end)
    assert ended == f"end {ROW} 1 {claim}" and _tasks(tmp_path) == []


def test_a_recipe_kind_still_runs_the_seat_job_driver(tmp_path: Path) -> None:
    driver, ended = _run(tmp_path, "discovery_response", "delivered")
    assert driver.startswith("-m workrunner_adapters.seat_job " + ROW) and ended == f"end {ROW} 1 done delivered"


def test_the_tick_starts_a_hand_over_row_as_a_work_runner_claim(tmp_path: Path) -> None:
    """The candidate line ``handover`` is the work runner's: claimed in workrunner mode, kind as_asked."""
    import shutil

    tick = tmp_path / "bin" / "ops-finisher-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-finisher-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")
    _exe(tmp_path / "bin" / "ops-triage", "#!/bin/sh\nexit 0\n")
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'echo "$*" >> {tmp_path}/ssh.log\n'
        'case "$*" in *finisher-awake*) echo finisher-awake ;; *"claim start"*) echo "STARTED x attempt 1" ;; esac\n',
    )
    home = tmp_path / "home"
    line = f"CAND\\tacme\\tops-acme\\t{ROW}\\tas_asked\\thandover"
    _exe(home / "bin" / "ss-env", f"#!/bin/sh\nprintf '{line}\\n'\n")
    spaces = {
        "workspaces": {
            "acme": {
                "app": "ops-acme",
                "seat_app": "hermes-acme",
                "workrunner": {"enabled_kinds": ["memo"]},
                "handover": {"reasons": ["change_to_filed"]},
            }
        }
    }
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    sent = (tmp_path / "ssh.log").read_text()
    assert f"/opt/ops/bin/ops-finisher-claim start {ROW} as_asked workrunner" in sent
    assert f"ops-finisher-claim orphans {ROW}" in sent  # offered: its claim is never orphaned while the row is open


def test_the_tick_leaves_a_hand_work_rows_task_on_its_workspace_once(tmp_path: Path) -> None:
    """A HANDWORK candidate line: the tick asks the workspace for its one inbox task, and asks no more once left."""
    import shutil

    tick = tmp_path / "bin" / "ops-finisher-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-finisher-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")
    _exe(tmp_path / "bin" / "ops-triage", "#!/bin/sh\nexit 0\n")
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'echo "$*" >> {tmp_path}/ssh.log\n'
        f'case "$*" in *finisher-awake*) echo finisher-awake ;; *--hand-work*) echo "HANDWORK {ROW} left" ;; esac\n',
    )
    home = tmp_path / "home"
    line = f"HANDWORK\\tacme\\tops-acme\\t{ROW}\\towed_no_owner:a_stop"
    _exe(home / "bin" / "ss-env", f"#!/bin/sh\nprintf '{line}\\n'\n")
    spaces = {"workspaces": {"acme": {"app": "ops-acme", "seat_app": "hermes-acme",
                                      "handover": {"reasons": ["change_to_filed"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    for _ in range(2):
        subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    sent = (tmp_path / "ssh.log").read_text()
    assert sent.count(f"/opt/ops/bin/ops-workrunner-run --hand-work {ROW} owed_no_owner:a_stop") == 1


def test_a_recipe_job_waits_for_a_live_hand_over_and_recipe_jobs_still_run_beside_each_other(tmp_path: Path) -> None:
    t = 4_000_000
    other = "01HQQQQQQQQQQQQQQQQQQQQQQQ"
    assert _claim(tmp_path, "start", RECIPE, "memo", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", other, "discovery_set", "workrunner", now=t + 1).split()[0] == "STARTED"
    _claim(tmp_path, "end", RECIPE, "1", "done", "delivered", now=t + 2)
    _claim(tmp_path, "end", other, "1", "done", "delivered", now=t + 2)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 3).split()[0] == "STARTED"
    third = "01HTTTTTTTTTTTTTTTTTTTTTTT"
    assert _claim(tmp_path, "start", third, "memo", "workrunner", now=t + 4).split() == [
        "WAIT",
        third,
        "documents",
        ROW,
    ]


def _drafting_kinds() -> list[str]:
    """Every drafting class the seat runs a job for (``workrunner_adapters/seat_job.py`` ``KIND_OF``), read from
    its source so a class added there and not to the claim's documents group fails here."""
    import ast

    src = Path(__file__).resolve().parents[3] / "workrunner_adapters" / "seat_job.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    node = next(
        n
        for n in tree.body
        if isinstance(n, (ast.Assign, ast.AnnAssign))
        and getattr(n.targets[0] if isinstance(n, ast.Assign) else n.target, "id", "") == "KIND_OF"
    )
    assert node.value is not None
    return list(ast.literal_eval(node.value))


def test_every_drafting_kind_and_its_revision_holds_a_hand_over(tmp_path: Path) -> None:
    """FALSIFIER: a drafting class missing from DOCUMENTS (a kind only a job makes, pleadings_chart or
    osc_response, as #4555 left it) runs beside a hand-over on the same matter and the same accounts."""
    kinds = _drafting_kinds()
    assert {"memo", "pleadings_chart", "osc_response"} <= set(kinds)
    t = 1_000_000
    for i, kind in enumerate(k for c in kinds for k in (c, f"revise_{c}")):
        home = tmp_path / str(i)
        home.mkdir()
        assert _claim(home, "start", RECIPE, kind, "workrunner", now=t).split()[0] == "STARTED", kind
        got = _claim(home, "start", ROW, "as_asked", "workrunner", now=t + 1).split()
        assert got == ["WAIT", ROW, "documents", RECIPE], kind


def _seat_answers(tmp: Path, line: str) -> str:
    """A stand-in for workrunner_adapters.handover_stops: records what it was asked and prints ``line``."""
    _exe(tmp / "handover", f'#!/bin/sh\necho "$*" >> {tmp}/handover.log\necho "{line}"\n')
    return str(tmp / "handover")


def test_a_held_revision_goes_to_the_hand_over_and_is_never_mailed(tmp_path: Path) -> None:
    """Today's miss, invented ids: a revision held on a stop no code was listed for goes to the workspace's
    hand-over, carrying its code and job, and the claim ends done (the tick mails only held claims). FALSIFIER:
    take the catch-all's hand-over out and this ends held, mailed to SMD."""
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened revise_no_such_number")
    _, ended = _run(tmp_path, "revise_mediation_brief", "help_revise_no_such_number", OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 done handed_over:revise_no_such_number"
    assert (tmp_path / "handover.log").read_text().split() == [
        ROW,
        "revise_mediation_brief",
        "workrunner_help_revise_no_such_number",
    ]
    assert _tasks(tmp_path) == []


def test_a_demand_failure_goes_to_the_hand_over_the_same_way(tmp_path: Path) -> None:
    """The variation: another lane, another ending shape (a demand content failure the kind declares), the same one rule."""
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened placeholder_in_paper")
    _, ended = _run(tmp_path, "demand_letter", "help_placeholder_in_paper", OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 done handed_over:placeholder_in_paper"


@pytest.mark.parametrize(
    "line", [f"HANDOVER {ROW} kept not_admitted", f"HANDOVER {ROW} kept seat_broker_unreachable", ""]
)
def test_a_hand_over_that_does_not_open_ends_held_and_is_mailed(tmp_path: Path, line: str) -> None:
    """An ask only SMD decides, a seat out of reach or no answer at all: held as before, so the tick mails SMD."""
    seam = _seat_answers(tmp_path, line)
    _, ended = _run(tmp_path, "revise_memo", "help_allowance_spent", OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 held workrunner_help_allowance_spent"


@pytest.mark.parametrize(
    ("end", "reason"),
    [
        ("needs_firm:which_set", "needs_firm:which_set"),  # a firm question: the agents there ask it
        ("asked_firm:which_set", "asked_firm:which_set"),
        ("workrunner_revise_delivered_file_missing", "workrunner_workrunner_revise_delivered_file_missing"),
        ("a_code_never_seen_before", "workrunner_a_code_never_seen_before"),
    ],
)
def test_every_held_ending_is_offered_to_the_hand_over_first(tmp_path: Path, end: str, reason: str) -> None:
    """The one rule (the Captain, 12-14): any ending that would hold the job goes to the workspace first."""
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened x_code")
    _, ended = _run(tmp_path, "memo", end, OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 done handed_over:x_code"
    assert (tmp_path / "handover.log").read_text().split()[2] == reason


def test_a_seat_out_of_reach_is_still_a_rerun_not_a_hand_over(tmp_path: Path) -> None:
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened x_code")
    _, ended = _run(tmp_path, "memo", "seat_unreachable:restart", OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 held seat_unreachable:restart" and not (tmp_path / "handover.log").exists()


@pytest.mark.parametrize(
    ("kind", "end", "seat_says", "claim", "task"),
    [
        # (1) the hand-over takes it: done, never mailed, no task.
        ("revise_memo", "help_rule_unmet", "opened rule_unmet", "done handed_over:rule_unmet", False),
        # (2) work nobody could finish: done, one hand-work task the workspace's next session takes.
        ("as_asked", "could_not:work_not_finished", "", "done could_not:work_not_finished", True),
        ("discovery_set", "could_not:form_not_stocked", "", "done could_not:form_not_stocked", True),
        # (3) an SMD page: one of the rule's two exceptions, or a hand-over that could not open.
        (
            "revise_memo",
            "stopped_stop_requested",
            "kept stop_requested",
            "held workrunner_stopped_stop_requested",
            False,
        ),
        ("memo", "help_rule_unmet", "kept seat_broker_unreachable", "held workrunner_help_rule_unmet", False),
        ("memo", "needs_firm:which_set", "", "held needs_firm:which_set", False),
    ],
)
def test_every_held_job_that_filed_nothing_reaches_exactly_one_of_the_three_endings(
    tmp_path: Path, kind: str, end: str, seat_says: str, claim: str, task: bool
) -> None:
    """Nothing dropped (the Captain, 12-14): finished by the hand-over, a hand-work task, or SMD paged (a held claim
    is what the tick mails). Never a done claim with neither a hand-over nor a task behind it."""
    run_home = tmp_path / "home" / "workrunner" / ROW
    run_home.mkdir(parents=True)
    if kind == "discovery_set":
        (run_home / "hand-work.order.json").write_text("{}")
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} {seat_says}" if seat_says else "")
    _, ended = _run(tmp_path, kind, end, OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 {claim}"
    assert bool(_tasks(tmp_path)) is task
    assert claim.startswith("held") or "handed_over:" in claim or task


def test_the_tick_hands_a_claim_held_by_ops_finisher_claim_over_by_the_same_rule(tmp_path: Path) -> None:
    """``ops-workrunner-run --handover <job> <reason>`` runs nothing but the rule and prints its line: the tick's
    call for an expired, stale or stalled claim before it would mail it."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{ROW}.json").write_text(json.dumps({"job": ROW, "kind": "revise_memo"}))
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        fake / "ops-finisher-claim",
        f'#!/bin/sh\n[ "$1" = retries ] && {{ echo "FINAL $2"; exit 0; }}\necho "$@" >> {tmp_path}/claim.log\n',
    )
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened expired")
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_REPO": str(repo), "OPS_FINISHER_BIN": str(fake),
           "OPS_WORKRUNNER_HANDOVER": seam}  # fmt: skip
    argv = [str(BIN / "ops-workrunner-run"), "--handover", ROW, "expired"]
    out = subprocess.run(argv, env=env, capture_output=True, text=True, check=True, timeout=25).stdout  # noqa: S603 - the script under test
    assert out.strip().splitlines()[-1] == f"HANDOVER {ROW} opened expired"
    assert (tmp_path / "handover.log").read_text().split() == [ROW, "revise_memo", "expired"]
    assert not (tmp_path / "claim.log").exists()  # the claim is the tick's to acknowledge


@pytest.mark.parametrize("end", ["", "memory_ceiling", "seat_unreachable:restart"])
def test_an_ending_the_claim_retries_is_retried_before_any_hand_over(tmp_path: Path, end: str) -> None:
    """The hand-over is the last resort (review of #4649): a machine kill, a memory ceiling or a seat out of reach
    with an attempt left goes through the claim's retry first, never to the workspace. FALSIFIER: offer it to the
    hand-over first and a run the next attempt would finish is handed over."""
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened x_code")
    _, ended = _run(tmp_path, "memo", end, retries="RETRY", OPS_WORKRUNNER_HANDOVER=seam)
    reason = {"": "crash_rc0", "memory_ceiling": "workrunner_memory_ceiling"}.get(end, end)
    assert ended == f"end {ROW} 1 held {reason}" and not (tmp_path / "handover.log").exists()


def test_the_claim_retries_a_kill_with_an_attempt_left_and_nothing_filed_and_nothing_else(tmp_path: Path) -> None:
    """``ops-finisher-claim retries``: the claim's one RERUN rule, as ``end`` applies it."""
    t = 4_000_000
    assert _claim(tmp_path, "start", RECIPE, "revise_memo", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "retries", RECIPE, "1", "crash_rc137", now=t + 1).split()[0] == "RETRY"
    assert _claim(tmp_path, "retries", RECIPE, "1", "workrunner_memory_ceiling", now=t + 1).split()[0] == "RETRY"
    assert _claim(tmp_path, "retries", RECIPE, "2", "crash_rc137", now=t + 1).split()[0] == "FINAL"  # no attempt left
    assert _claim(tmp_path, "retries", RECIPE, "1", "workrunner_help_rule_unmet", now=t + 1).split()[0] == "FINAL"
    filed = tmp_path / "workrunner" / RECIPE
    filed.mkdir(parents=True)
    (filed / "filed.json").write_text("{}")
    assert _claim(tmp_path, "retries", RECIPE, "1", "crash_rc137", now=t + 1).split()[0] == "FINAL"  # filed
