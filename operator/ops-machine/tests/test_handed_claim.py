"""A handed request row on the workspace: one claim at a time per matter or thread beside other handed requests, never
beside a live recipe document task nor ahead of a task of the group waiting on a usage limit, carried by its own driver
under its own wall, and a could-not ending is over (docs/plans/document-deliverables/map.md)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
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
    argv = [str(BIN / "ops-coordinator-take"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


MATTER = "m00000000000000aa"
OTHER = "m00000000000000bb"


def test_a_hand_over_waits_only_while_another_live_hand_over_is_on_its_matter(tmp_path: Path) -> None:
    """FALSIFIER: drop the keys and a handed request waits on every live claim of the documents group: a firm's
    requests, all handed requests, start one per tick whatever their matter (2026-12-15)."""
    t = 1_000_000
    first = "01HFFFFFFFFFFFFFFFFFFFFFFF"
    assert _claim(tmp_path, "start", first, "as_asked", "workrunner", MATTER, now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", MATTER, now=t + 1).split() == [
        "WAIT",
        ROW,
        "documents",
        first,
    ]
    assert _claim(tmp_path, "start", RECIPE, "as_asked", "workrunner", OTHER, now=t + 2).split()[0] == "STARTED"
    _claim(tmp_path, "end", first, "1", "done", "to_monitor", now=t + 3)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", MATTER, now=t + 4).split()[0] == "STARTED"


def test_a_hand_over_waits_while_a_recipe_document_task_is_live_whatever_its_keys(tmp_path: Path) -> None:
    """FALSIFIER: let the keys decide between a handed request and a recipe task (whose claim names no matter) and
    the handed request runs beside a recipe task on its matter, both filing a revision; the recipe task waits too."""
    t = 1_500_000
    assert _claim(tmp_path, "start", RECIPE, "discovery_response", "workrunner", now=t).split()[0] == "STARTED"
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", MATTER, now=t + 1).split() == [
        "WAIT",
        ROW,
        "documents",
        RECIPE,
    ]
    _claim(tmp_path, "end", RECIPE, "1", "done", "delivered", now=t + 2)
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", MATTER, now=t + 3).split()[0] == "STARTED"
    third = "01HTTTTTTTTTTTTTTTTTTTTTTT"
    assert _claim(tmp_path, "start", third, "memo", "workrunner", now=t + 4).split() == [
        "WAIT",
        third,
        "documents",
        ROW,
    ]


def test_a_hand_over_waits_while_a_recipe_task_waits_on_a_usage_limit_but_not_on_smd(tmp_path: Path) -> None:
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


def _run(tmp: Path, kind: str, end: str, **extra: str) -> tuple[str, str]:
    """ops-coordinator-run on one claim of ``kind`` whose driver prints ``end``: (the driver's argv, the claim's end)."""
    home, repo, fake = tmp / "home", tmp / "repo", tmp / "bin"
    (home / "finisher" / "claims").mkdir(parents=True, exist_ok=True)
    (home / "finisher" / "claims" / f"{ROW}.json").write_text(json.dumps({"job": ROW, "kind": kind}))
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        "#!/bin/sh\n"
        'case "$*" in *--check-kind*) exit 0 ;; -c*) echo 3600; exit 0 ;; esac\n'
        f'echo "$*" > {tmp}/driver\necho "WORKRUNNER_END {ROW} {end}"\n',
    )
    _exe(fake / "ops-coordinator-take", f'#!/bin/sh\necho "$@" >> {tmp}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "document_deliverables" / "support" / "worker_cli.py").write_text("no_subscription\n")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
        **extra,
    }
    subprocess.run([str(BIN / "ops-coordinator-run"), ROW, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test
    return (tmp / "driver").read_text(), (tmp / "claim.log").read_text().strip()


def test_a_hand_over_runs_its_own_driver_and_a_could_not_ending_is_over(tmp_path: Path) -> None:
    driver, ended = _run(tmp_path, "as_asked", "could_not:check_blocked")
    assert driver.startswith("-m document_deliverables.plumbing.take " + ROW)
    assert ended == f"end {ROW} 1 done could_not:check_blocked"


def test_a_request_passed_on_at_intake_is_taken_by_the_eight_components_whatever_the_switch_says(
    tmp_path: Path,
) -> None:
    """The one driver of a handed request; its task is left for bin/ops-supervisor, never in the form a person takes.
    FALSIFIER:
    read the switch here, and a request is taken by code nothing here can finish."""
    for n, value in enumerate((None, True, "standalone")):
        tmp = tmp_path / str(n)
        at = tmp / "repo" / "operator" / "ops-machine" / "workspaces.json"
        at.parent.mkdir(parents=True, exist_ok=True)
        monitor = {} if value is None else {"eight": value}
        at.write_text(json.dumps({"workspaces": {"x": {"seat_app": "hermes-x", "monitor": monitor}}}))
        driver, ended = _run(tmp, "as_asked", "to_monitor")
        assert (
            driver.startswith("-m document_deliverables.plumbing.take " + ROW)
            and ended == f"end {ROW} 1 done to_monitor"
        )
        (task,) = _tasks(tmp)
        assert re.fullmatch(rf"monitor-[0-9]{{8}}T[0-9]{{6}}-{ROW}\.md", task.name)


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
        f"Handed request row: {ROW}",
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


def test_a_recipe_task_ended_as_hand_work_leaves_the_same_task_naming_its_order(tmp_path: Path) -> None:
    """A discovery set whose form alone could not be filled (no served copy stocked) ends could_not with its order
    kept as codes beside it (seat_order.hand_work): the same one task, naming the matter and the order file. A
    recipe task's could_not with no order kept (litigation's list allowance) leaves none (below). FALSIFIER: the
    old guard, as_asked alone, leaves no task and the task waits on nobody."""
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


def test_a_recipe_kind_still_runs_the_seat_task_driver(tmp_path: Path) -> None:
    driver, ended = _run(tmp_path, "discovery_response", "delivered")
    assert (
        driver.startswith("-m document_deliverables.support.seat_task " + ROW)
        and ended == f"end {ROW} 1 done delivered"
    )


def test_the_tick_starts_a_hand_over_row_as_a_work_runner_claim(tmp_path: Path) -> None:
    """The candidate line ``handover`` is the workspace's: claimed in ``workrunner`` mode, kind as_asked."""
    tick = tmp_path / "bin" / "ops-coordinator-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-coordinator-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")
    shutil.copy(BIN / "ops-bounded", tick.parent / "ops-bounded")  # and every call it waits on under this
    _exe(tmp_path / "bin" / "ops-triage", "#!/bin/sh\nexit 0\n")
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'echo "$*" >> {tmp_path}/ssh.log\n'
        'case "$*" in *finisher-awake*) echo finisher-awake ;; *"take start"*) echo "STARTED x attempt 1" ;; esac\n',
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
    assert f"/opt/ops/bin/ops-coordinator-take start {ROW} as_asked workrunner" in sent
    assert f"ops-coordinator-take orphans {ROW}" in sent  # offered: its claim is never orphaned while the row is open


def test_a_recipe_task_waits_for_a_live_hand_over_and_recipe_tasks_still_run_beside_each_other(tmp_path: Path) -> None:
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
    """Every drafting class the seat runs a task for (``document_deliverables/support/row_home.py`` ``KIND_OF``), read from
    its source so a class added there and not to the claim's documents group fails here."""
    import ast

    src = Path(__file__).resolve().parents[2] / "document_deliverables" / "support" / "row_home.py"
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
    """FALSIFIER: a drafting class missing from DOCUMENTS (a kind only a task makes, pleadings_chart or
    osc_response, as #4555 left it) runs beside a handed request on the same matter and the same accounts."""
    kinds = _drafting_kinds()
    assert {"memo", "pleadings_chart", "osc_response"} <= set(kinds)
    t = 1_000_000
    for i, kind in enumerate(kinds):
        home = tmp_path / str(i)
        home.mkdir()
        assert _claim(home, "start", RECIPE, kind, "workrunner", now=t).split()[0] == "STARTED", kind
        got = _claim(home, "start", ROW, "as_asked", "workrunner", MATTER, now=t + 1).split()
        assert got == ["WAIT", ROW, "documents", RECIPE], kind


def _seat_answers(tmp: Path, line: str) -> str:
    """A stand-in for document_deliverables.support.handed_stops: records what it was asked and prints ``line``."""
    _exe(tmp / "handover", f'#!/bin/sh\necho "$*" >> {tmp}/handover.log\necho "{line}"\n')
    return str(tmp / "handover")


def test_a_held_revision_goes_to_the_hand_over_and_is_never_mailed(tmp_path: Path) -> None:
    """Today's miss, invented ids: a revision held on a stop no code was listed for goes to the workspace's
    handed request, carrying its code and task, and the claim ends done (the tick mails only held claims). FALSIFIER:
    take the catch-all's handed request out and this ends held, mailed to SMD."""
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened revise_no_such_number")
    _, ended = _run(tmp_path, "revise_mediation_brief", "help_revise_no_such_number", OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 done handed_over:revise_no_such_number"
    assert (tmp_path / "handover.log").read_text().split() == [
        ROW,
        "revise_mediation_brief",
        "help_revise_no_such_number",
    ]
    assert _tasks(tmp_path) == []


def test_a_demand_failure_goes_to_the_hand_over_the_same_way(tmp_path: Path) -> None:
    """The variation: another kind of work, another ending shape (a demand content failure the kind declares), the same
    one rule."""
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


@pytest.mark.parametrize("end", ["needs_firm:which_set", "asked_firm:which_set", "seat_unreachable:restart", ""])
def test_an_ending_that_is_not_a_hold_of_the_work_is_never_offered_to_the_hand_over(tmp_path: Path, end: str) -> None:
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} opened x_code")
    _run(tmp_path, "memo", end, OPS_WORKRUNNER_HANDOVER=seam)
    assert not (tmp_path / "handover.log").exists()


@pytest.mark.parametrize(
    ("kind", "end", "seat_says", "claim", "task"),
    [
        # (1) the handed request takes it: done, never mailed, no task.
        ("revise_memo", "help_rule_unmet", "opened rule_unmet", "done handed_over:rule_unmet", False),
        # (2) work nobody could finish: done, one hand-work task the workspace's next session takes.
        ("as_asked", "could_not:work_not_finished", "", "done could_not:work_not_finished", True),
        ("discovery_set", "could_not:form_not_stocked", "", "done could_not:form_not_stocked", True),
        # (3) an SMD page: an ask only SMD decides, or a handed request that could not open.
        ("revise_memo", "help_allowance_spent", "kept not_admitted", "held workrunner_help_allowance_spent", False),
        ("memo", "help_rule_unmet", "kept seat_broker_unreachable", "held workrunner_help_rule_unmet", False),
        ("memo", "needs_firm:which_set", "", "held needs_firm:which_set", False),
    ],
)
def test_every_held_task_that_filed_nothing_reaches_exactly_one_of_the_three_endings(
    tmp_path: Path, kind: str, end: str, seat_says: str, claim: str, task: bool
) -> None:
    """Nothing dropped (the Captain, 12-14): finished by the handed request, a hand-work task, or SMD paged (a held
    claim is what the tick mails). Never a done claim with neither a handed request nor a task behind it."""
    run_home = tmp_path / "home" / "workrunner" / ROW
    run_home.mkdir(parents=True)
    if kind == "discovery_set":
        (run_home / "hand-work.order.json").write_text("{}")
    seam = _seat_answers(tmp_path, f"HANDOVER {ROW} {seat_says}" if seat_says else "")
    _, ended = _run(tmp_path, kind, end, OPS_WORKRUNNER_HANDOVER=seam)
    assert ended == f"end {ROW} 1 {claim}"
    assert bool(_tasks(tmp_path)) is task
    assert claim.startswith("held") or "handed_over:" in claim or task


# The release gate (the walled agent's canary) guards the walled agent alone (the Captain, 2026-12-17): a handed request
# row bound for the eight components starts none, so a canary that will not pass never holds it; a run that can start the
# walled agent still waits on it exactly as before.
_FAILING_AGENT = (
    '#!/bin/sh\necho canary-called >> {tmp}/agent.log\ncase "$1" in --accounts) echo SUBSCRIPTION ;; esac\nexit 1\n'
)


def _gated(tmp: Path, kind: str, end: str) -> tuple[bool, str]:
    """ops-coordinator-run with a walled agent whose canary never passes: (whether the driver ran, the claim's end)."""
    agent = tmp / "agent"
    _exe(agent, _FAILING_AGENT.format(tmp=tmp))
    try:
        _run(tmp, kind, end, OPS_WORKRUNNER_AGENT=str(agent))
    except FileNotFoundError:  # the driver never ran, so it left no argv
        return False, (tmp / "claim.log").read_text().strip()
    return True, (tmp / "claim.log").read_text().strip()


def test_a_hand_over_bound_for_the_lead_runs_though_the_canary_fails(tmp_path: Path) -> None:
    """FALSIFIER: gate every run again and this row ends waiting needs_smd:workrunner_canary_failed, its driver
    never started; a firm's request held for SMD by a check on an agent that never runs."""
    ran, ended = _gated(tmp_path, "as_asked", "to_monitor")
    assert ran
    assert ended == f"end {ROW} 1 done to_monitor"
    assert not (tmp_path / "agent.log").exists()


@pytest.mark.parametrize("kind", ["memo", "revise_discovery_response", "medical_chronology"])
def test_a_recipe_task_still_waits_on_a_failed_canary(tmp_path: Path, kind: str) -> None:
    """FALSIFIER: skip the gate by kind wrongly and a recipe task starts the walled agent on an unproven image."""
    ran, ended = _gated(tmp_path, kind, "delivered")
    assert not ran
    assert ended == f"end {ROW} 1 waiting needs_smd:workrunner_canary_failed"
