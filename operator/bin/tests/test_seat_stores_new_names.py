"""What a seat stores is said in the Product Definition's names (docs/plans/product-definition/code-names.md, slice E).

A program holds a field by its known name and stores it through ``records_contract/both_names.py``; the names no
program holds, a table, a column, a folder and a file, are the new ones wherever they are said. This holds the second
half over every program's own text. What each writer stores is held where the writer is tested, and what every reader
hears in ``test_seat_reads_both_names.py``.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
for at in (OPERATOR, OPERATOR / "runners/tasks", OPERATOR / "connectors/_contract"):
    sys.path.insert(0, str(at))

from records_contract import both_names  # noqa: E402 - the path is set just above
from tasks import work_kind_proof, work_kinds  # noqa: E402 - the path is set just above
from workspace_broker import smd_owed, task_tables  # noqa: E402 - the path is set just above

SEAT = ("workspace_broker", "runners/tasks/tasks", "hermes-smd-overlay/shared", "hermes-smd-overlay/plugins")
#: A folder or a file of the seat's run directory under the name before.
PLACE = re.compile(r"(?<![\w-])((demand|drafting|litigation|negotiation|\{\w+\}|X)-jobs|lane-(proofs|holds?))\b")
SQL = re.compile(r"\b(INSERT INTO|UPDATE|SELECT|DELETE FROM|CREATE (TABLE|INDEX|UNIQUE))\b")
_COLUMNS = {old for moved in task_tables.LATER_COLUMNS.values() for old in moved} | {task_tables.COLUMN[0]}
#: A table or a column under the name before. One asked for by a new name and answered ``AS`` the known one, which the
#: program holds, is no column; nor is a field read inside a JSON text.
STORED = re.compile(
    r"(?<!AS )(?<!\$\.)(?<![\w:])("
    + "|".join(sorted({*task_tables.TABLES, *task_tables.LATER_TABLES, *_COLUMNS}))
    + r")\b"
)
#: Programs that say a name before and store nothing under it, each with why.
ELSEWHERE = {
    "runners/tasks/tasks/workspace_take.py": "a hold kept before the move is still found in its task's folder",
}


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):  # an f-string's holes read as one word
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
    return None


def said(source: str) -> set[str]:
    """The names before that a program's text says as a place, or in its SQL; its docstrings say nothing to a store."""
    tree = ast.parse(source)
    prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    texts = [t for n in ast.walk(tree) if id(n) not in prose and (t := _text(n)) is not None]
    return {m.group(1) for t in texts for m in PLACE.finditer(t)} | {
        m.group(1) for t in texts if SQL.search(t) for m in STORED.finditer(t)
    }


def test_no_seat_program_names_a_table_a_folder_or_a_file_the_way_it_was() -> None:
    programs = {
        str(p.relative_to(OPERATOR)): said(p.read_text(encoding="utf-8"))
        for root in SEAT
        for p in (OPERATOR / root).rglob("*.py")
        if not {"tests", "build", ".venv"} & set(p.parts)
    }
    assert len(programs) > 300  # the roots still hold the seat's programs
    assert {f: sorted(w) for f, w in programs.items() if w and f not in ELSEWHERE} == {}
    assert sorted(f for f in ELSEWHERE if not programs[f]) == [], "an entry that excuses nothing goes"


def test_this_release_says_it_writes_the_new_names_and_both_lists_are_moved_to_them() -> None:
    assert both_names.IMAGE == {"writes": 2, "undoes": 2}
    assert (task_tables.IN_USE, task_tables.LATER_IN_USE) == (1, 1)
    assert work_kinds.KIND_TASKS_DIR == {
        "medchron": "tasks",
        **{k: f"{k}-tasks" for k in ("demand", "drafting", "litigation", "negotiation")},
    }
    assert work_kind_proof.AUTHORED_NAME == "kind-proofs.yaml"


def test_every_owed_kind_a_program_holds_that_has_a_new_name_is_stored_under_it() -> None:
    kinds = {v for k, v in vars(smd_owed).items() if k.startswith("KIND_") and isinstance(v, str)}
    renamed = {k for k in kinds if "job" in k}
    assert renamed and all("job" not in both_names.stored_word(k) for k in renamed)
    assert all(both_names.heard(both_names.stored_word(k)) == k for k in kinds)


@pytest.mark.parametrize(
    "line",
    [
        'at = run_dir / "demand-jobs"',
        'at = run_dir / f"{kind}-jobs"',
        'p = run_dir / "lane-proofs.yaml"',
        'conn.execute("INSERT INTO drafting_spend (job_id, at) VALUES (?, ?)")',
        'conn.execute("SELECT text FROM handover_deliveries")',
        'conn.execute(f"UPDATE drafting_waiting SET after_job_id = ? WHERE {where}")',
    ],
)
def test_the_check_can_fail(line: str) -> None:
    assert said(line)
    assert not said('"""' + line.replace('"', "'") + '"""')


@pytest.mark.parametrize(
    "line",
    ['q = "SELECT task_id AS job_id FROM drafting_spend"', "q = \"SELECT json_extract(m, '$.job_id') FROM audit_log\""],
)
def test_a_known_name_held_or_read_is_no_store(line: str) -> None:
    assert not said(line)
