"""The names a stored value has been said by, and the one a reader asks for (``records_contract/both_names.py``)."""

from __future__ import annotations

import itertools
import json
import sqlite3

import pytest
from records_contract import both_names as bn

ONE, TWO = "01J" + "0" * 22 + "A", "01J" + "0" * 22 + "B"


@pytest.mark.parametrize("name", bn.FIELDS.values())
def test_the_sql_and_the_field_reader_agree_on_every_pair(name: str) -> None:
    """MUTATION: let the later name win in one of them, or drop the ULID test in one, and they part."""
    new = next(n for n, known in bn.FIELDS.items() if known == name)
    conn = sqlite3.connect(":memory:")
    values = (ONE, TWO, None, "a word", 7)
    entries = [{}, *({k: v} for k in (name, new) for v in values)]
    entries += [
        dict(zip(order, pair)) for pair in itertools.product(values, values) for order in ((name, new), (new, name))
    ]
    for said in entries:
        asked = conn.execute(f"SELECT {bn.sql(name, '?1')}", (json.dumps(said),)).fetchone()[0]
        assert asked == bn.fields(said).get(name), said


def test_an_id_that_is_not_ours_stays_where_it_is() -> None:
    for theirs in ("9f2d3c-runtime", "01j" + "0" * 23, ONE + "A", 5, None):
        assert bn.fields({"task_id": theirs}) == {"task_id": theirs}
    assert bn.fields({"task_id": ONE, "tool": "x"}) == {"job_id": ONE, "tool": "x"}


def test_fields_reads_every_depth_and_leaves_the_rest() -> None:
    said = {"tasks": [{"work_kind": "demand", "revise": {"prior_task_id": ONE}}], "words": "work_kind", "n": 1}
    assert bn.fields(said) == {
        "tasks": [{"lane": "demand", "revise": {"prior_job_id": ONE}}],
        "words": "work_kind",
        "n": 1,
    }
    assert [bn.fields(x) for x in ("work_kind", None, 3)] == ["work_kind", None, 3]


def test_a_common_word_is_a_name_only_in_a_tasks_own_file() -> None:
    assert bn.fields({"task": ONE}) == {"task": ONE}
    assert bn.file_fields({"task": ONE, "task_cap_usd": 4.0}) == {"job": ONE, "job_cap_usd": 4.0}


def test_a_word_is_heard_whole_or_before_its_colon() -> None:
    assert bn.heard("drafting_task:x:1") == "drafting_job:x:1"
    assert bn.heard("handed_covered:x") == "handover_covered:x"
    for as_it_is in ("", "drafting_job:x", "drafting_tasks", "other: drafting_task", "handed_over"):
        assert bn.heard(as_it_is) == as_it_is
    for new, known in bn.WORDS.items():
        assert (bn.heard(new), bn.heard(known), bn.spellings(known)) == (known, known, (known, new))
    assert bn.spellings("records_not_handed") == ("records_not_handed",) * 2


def test_a_row_hears_its_fields_and_the_words_they_say() -> None:
    said = {"task_id": ONE, "kind": "drafting_task_stopped", "reason": "task_stopped", "detail": "task_stopped"}
    assert bn.row(said) == {
        "job_id": ONE,
        "kind": "drafting_job_stopped",
        "reason": "job_stopped",
        "detail": "task_stopped",
    }


def test_the_hand_over_switch_is_heard_by_either_key() -> None:
    assert bn.switch({"handed_reasons": ["request"]}, "handover_reasons") == ["request"]
    assert bn.switch({"handover_options": [], "handed_options": ["tasks"]}, "handover_options") == []
    assert bn.switch({}, "handover_options") is None
