"""What a seat stores is said in the Product Definition's names (docs/plans/product-definition/code-names.md, slice E).

A program holds a field by its known name and stores it through ``records_contract/both_names.py``; the names no
program holds, a table, a column, a folder and a file, are the new ones wherever they are said. This holds the second
half over every program's own text. What each writer stores is held where the writer is tested, and what every reader
hears in ``test_seat_reads_both_names.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
for at in (OPERATOR, OPERATOR / "runners/tasks", OPERATOR / "connectors/_contract"):
    sys.path.insert(0, str(at))

from records_contract import both_names  # noqa: E402 - the path is set just above
from tasks import work_kind_proof, work_kinds  # noqa: E402 - the path is set just above
from workspace_broker import smd_owed, task_tables  # noqa: E402 - the path is set just above

sys.path.insert(0, str(OPERATOR.parent / "scripts/rename"))
import own_names  # noqa: E402 - the check itself, which ``code_words.py --check`` runs on every tree

BEFORE = own_names.stored_before(OPERATOR.parent)


def said(source: str) -> set[str]:
    return own_names.said_before(source, BEFORE)


def test_no_seat_program_names_a_table_a_folder_or_a_file_the_way_it_was() -> None:
    programs = own_names.seat_programs(OPERATOR.parent)
    assert len(programs) > 300  # the roots still hold the seat's programs
    assert own_names.asks_before(OPERATOR.parent, programs) == []
    stale = [f for f in own_names.LOOKED_FOR if not said(programs[f])]
    assert stale == [], "an entry that excuses nothing goes"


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
    renamed = {k for k in kinds if both_names.heard(k.replace("task", "job")) == k != k.replace("task", "job")}
    assert renamed and not [k for k in kinds if "job" in both_names.stored_word(k)]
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
        'conn.execute("SELECT 1 FROM smd_owed o LEFT JOIN handover_deliveries d ON d.owed_id = o.id")',
        "conn.execute(\"SELECT json_extract(metadata, '$.job_id') FROM audit_log\")",
    ],
)
def test_the_check_can_fail(line: str) -> None:
    assert said(line)
    assert not said('"""' + line.replace('"', "'") + '"""')


@pytest.mark.parametrize(
    "line",
    [
        'q = "SELECT task_id AS job_id FROM drafting_spend"',
        "q = \"SELECT json_extract(m, '$.task_id') FROM audit_log\"",
    ],
)
def test_a_name_held_or_the_new_name_asked_for_is_no_store(line: str) -> None:
    assert not said(line)
