"""What a seat stores keeps its old spelling until slice E (docs/plans/product-definition/code-names.md).

The programs that read a seat from outside hear both spellings (``bin/lib/seat_names.py``, held by
``test_stored_names_heard.py``). The seat's own readers of its Record and its queues know only the old one, so a seat
that wrote a new one first would not find its own past acts. Slice E changes the writers and this file together, once
those readers hear both.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
for at in (OPERATOR, OPERATOR / "runners/tasks"):
    sys.path.insert(0, str(at))

from tasks import work_kinds  # noqa: E402 - the path is set just above
from workspace_broker import smd_owed, work_kind_takers  # noqa: E402 - the path is set just above

SEAT = ("workspace_broker", "runners/tasks/tasks", "hermes-smd-overlay/shared", "hermes-smd-overlay/plugins")
KIND = "medchron|demand|drafting|litigation|negotiation|records"
#: A key of a Record entry or a stored row.
KEY = re.compile(r"(prior_|after_|wake_|exclude_)?task_ids?|work_kinds?|task_state")
#: An ending or an owed item's kind, a run folder, and the sentence the watch reads a task's id out of.
WORD = re.compile(
    rf"\b({KIND}|workspace|other)_task_stopped\b|\btask_stopped\b|\b({KIND})_task_(failed|held)\b"
    rf"|(?<![\w-])({KIND})-tasks\b|\btask \S+ had ended\b"
)
#: Files that hold a new key and store it nowhere an old reader looks, each with why.
ELSEWHERE = {
    "workspace_broker/handed_record.py": "the hand-over's own entries, which said work_kind from the first one",
    "workspace_broker/drafting_usage.py": "the drafting cost limit's own setting, which said work_kinds from the first",
    "workspace_broker/drafting_usage_store.py": "the drafting cost limit's own table, which only this module reads",
    "workspace_broker/task_tables.py": "the boot's move of a table's column, forward and back",
    "workspace_broker/task_measures.py": "the column's name, asked of the table itself",
    "runners/tasks/tasks/release_drain.py": "the heartbeat, which bin/lib/fleet/drain.py reads in both spellings",
    "runners/tasks/tasks/litigation/reassign/select.py": "Smokeball's tasks, not ours",
    "hermes-smd-overlay/shared/handed_cards.py": "a request card, which the console reads in both spellings",
    "hermes-smd-overlay/shared/request_cards.py": "a request card, which the console reads in both spellings",
    "hermes-smd-overlay/shared/casework_acts.py": "Smokeball's tasks, not ours",
    "hermes-smd-overlay/plugins/hermes-smd-escalation/casework_reply.py": "Smokeball's tasks, not ours",
    "hermes-smd-overlay/plugins/hermes-smd-audit/__init__.py": "the runtime's own task id",
    "hermes-smd-overlay/plugins/hermes-smd-audit/emit.py": "the runtime's own task id",
    "hermes-smd-overlay/plugins/hermes-smd-record-store/path_fence.py": "the runtime's own task id",
}


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):  # an f-string's holes read as one word
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
    return None


def said(source: str) -> tuple[set[str], set[str]]:
    """The new keys and the new words a program's text says; its docstrings say nothing to a reader."""
    tree = ast.parse(source)
    prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    texts = [t for n in ast.walk(tree) if id(n) not in prose and (t := _text(n)) is not None]
    return {t for t in texts if KEY.fullmatch(t)}, {m.group(0) for t in texts for m in WORD.finditer(t)}


def _programs() -> dict[str, tuple[set[str], set[str]]]:
    return {
        str(p.relative_to(OPERATOR)): said(p.read_text(encoding="utf-8"))
        for root in SEAT
        for p in (OPERATOR / root).rglob("*.py")
        if not {"tests", "build", ".venv"} & set(p.parts)
    }


def test_no_seat_program_stores_a_new_spelling_before_its_readers_know_it():
    programs = _programs()
    assert len(programs) > 300  # the roots still hold the seat's programs
    assert {f: sorted(w) for f, (_, w) in programs.items() if w} == {}
    keyed = {f for f, (keys, _) in programs.items() if keys}
    assert sorted(keyed - set(ELSEWHERE)) == [], "a Record entry or stored row takes its new key in slice E"
    assert sorted(set(ELSEWHERE) - keyed) == [], "an entry that excuses nothing goes"


def test_the_folders_and_the_owed_kinds_are_the_ones_the_readers_open():
    assert work_kinds.KIND_TASKS_DIR == {
        "medchron": "jobs",
        **{k: f"{k}-jobs" for k in ("demand", "drafting", "litigation", "negotiation")},
    }
    kinds = {v for k, v in vars(smd_owed).items() if k.startswith("KIND_") and isinstance(v, str)}
    assert {k for k in kinds if "_job_stopped" in k} and not {k for k in kinds if "task" in k}
    assert work_kind_takers.DOCUMENT_DELIVERABLES == "workrunner"


@pytest.mark.parametrize(
    "line",
    [
        'row = {"task_id": job_id}',
        'row["work_kind"] = kind',
        'KIND = "drafting_task_stopped"',
        'reason = "task_stopped"',
        'at = run_dir / "demand-tasks"',
        'detail = f"addition to the memo; task {job_id} had ended {state}"',
    ],
)
def test_the_check_can_fail(line):
    assert any(said(line))
    assert not any(said('"""' + line.replace('"', "'") + '"""'))
