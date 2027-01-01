"""Every list of kinds the task runner holds equals operator/contracts/work-kinds.yaml.

The declaration is generated into ``tasks/work_kinds.py``. Each list below was a
hand copy; this compares it with the generated constant (by the column that
says how it differs), so a kind of work added to the yaml and missed here, or a hand
list edited alone, fails.
"""

from __future__ import annotations

from tasks import work_kinds as jl
from tasks import work_kind_proof, work_kind_proof_cli, work_kind_modules, stop
from tasks.proof import watch


def test_work_kind_proof_covers_every_queued_work_kind_by_its_skill() -> None:
    assert work_kind_proof.SKILLS == {work_kind: jl.KIND_SKILL[work_kind] for work_kind in jl.QUEUED_KINDS}


def test_each_queued_work_kinds_queue_and_task_dirs() -> None:
    assert work_kind_proof_cli.QUEUES == jl.KIND_QUEUE_DIR
    assert work_kind_proof_cli.TASKS == jl.KIND_TASKS_DIR


def test_the_stop_tool_knows_each_queued_work_kinds_dirs_and_pid() -> None:
    assert stop.WORK_KINDS == {
        work_kind: (jl.KIND_TASKS_DIR[work_kind], jl.KIND_CHILD_PID[work_kind]) for work_kind in jl.QUEUED_KINDS
    }


def test_the_watch_answers_each_work_kind_under_its_task_kind() -> None:
    assert watch.REPLY_KIND == jl.KIND_TASK_KIND


def test_the_daemon_starts_a_module_for_every_declared_work_kind() -> None:
    named = {
        cls.__dict__["WORK_KIND"]
        for name in work_kind_modules.WORK_KINDS
        for cls in vars(work_kind_modules._module(name)).values()
        if isinstance(cls, type)
        and cls.__module__ == work_kind_modules._module(name).__name__
        and "WORK_KIND" in cls.__dict__
    }
    # An SMD note keeps its task kind (the broker's note_send binds note_job) but has no daemon kind since
    # 2026-12-12: the broker records and sends it itself. Records has none since 2026-12-25: the workspace's
    # roles answer it.
    assert named == set(jl.WORK_KINDS) - {"note", "records"}
