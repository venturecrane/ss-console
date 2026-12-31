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


#: What a program may hold: ours, another's id beside or in place of it, nothing said, and names inside names.
HELD = [
    {name: v} | extra
    for name in bn.FIELDS.values()
    for v in (ONE, "drafting", "", None, 7, {"job_id": TWO}, [{"lane": "demand", "prior_job": TWO}])
    for extra in ({}, {"task_id": "9f2d3c-runtime"}, {"task_id": None}, {"kind": "note_job", "reason": "job_stopped"})
]


def _spoken(said: object) -> object:
    """Without the fields that say nothing: a reader asks with ``get``."""
    return {k: v for k, v in said.items() if v is not None} if isinstance(said, dict) else said


@pytest.mark.parametrize("held", HELD, ids=map(str, range(len(HELD))))
def test_what_is_stored_reads_back_as_it_was_held(held: dict) -> None:
    """The release before has these readers and no writer: it must hear every spelling this one stores.

    MUTATION: store any ``job_id`` as ``task_id`` (drop the ULID test), or over another's ``task_id``."""
    assert _spoken(bn.fields(bn.stored(held))) == _spoken(held)
    assert _spoken(bn.row(bn.stored_row(held))) == _spoken(held)
    assert bn.stored(bn.stored(held)) == bn.stored(held)


def test_what_is_stored_says_the_new_names() -> None:
    held = {"job_id": ONE, "lane": "demand", "kind": "demand_job", "tasks": [{"lane": "note", "prior_job_id": TWO}]}
    said = {"task_id": ONE, "work_kind": "demand", "kind": "demand_task", "tasks": [{"work_kind": "note", "prior_task_id": TWO}]}  # fmt: skip
    assert bn.stored_row(held) == said
    assert bn.stored_file({"job": ONE, "by_lane": {}, "job_cap_usd": 1.0}) == {"task": ONE, "by_work_kind": {}, "task_cap_usd": 1.0}  # fmt: skip
    assert bn.stored({"job": ONE}) == {"job": ONE}
    assert bn.stored_word("drafting_job:x:1") == "drafting_task:x:1"


@pytest.mark.parametrize("how", [{}, {"separators": (",", ":")}, {"ensure_ascii": False}])
def test_a_text_keeps_the_way_it_was_written(how: dict) -> None:
    """A few queries look for ``"proposal_id":"x"`` in the text itself. MUTATION: always write it out one way."""
    held = {"job_id": ONE, "said": "\u00a7 1", "proposal_id": "x"}
    assert bn.stored_text(json.dumps(held, **how)) == json.dumps({**{"task_id": ONE}, "said": "\u00a7 1", "proposal_id": "x"}, **how)  # fmt: skip


@pytest.mark.parametrize("raw", [None, "", "not json", "[1, 2]", '{"b":1,  "a":2}', '{"task_id": "9f2d3c"}', 7])
def test_a_text_with_no_name_of_ours_is_stored_as_it_came(raw: object) -> None:
    assert bn.stored_text(raw) is raw


@pytest.mark.parametrize(
    "said",
    [
        {"job_id": ONE, "plan": [{"id": "work_kind", "n": None}, {"lane": None}]},
        {"job_id": ONE, "plan": [{"deep": [{"work_kind_key": "demand"}]}]},
        {"words": 'they wrote "task_id" here', "task_id": TWO},
        [{"task_id": ONE}, 3, None],
        {},
        "a word",
    ],
)
def test_a_file_read_without_the_walk_says_what_the_walk_says(said: object, tmp_path) -> None:
    """MUTATION: look for the new names at the top of the file only, and the deep one is not heard."""
    (tmp_path / "f.json").write_text(json.dumps(said, indent=1))
    assert bn.read_json(tmp_path / "f.json") == bn.fields(said)


def test_a_file_with_none_of_the_new_names_is_not_walked(tmp_path, monkeypatch) -> None:
    (tmp_path / "f.json").write_text(json.dumps({"job_id": ONE, "cursor": [{"id": "a"}] * 3}))
    monkeypatch.setattr(bn, "fields", lambda said: pytest.fail("walked"))
    assert bn.read_json(tmp_path / "f.json")["job_id"] == ONE


def test_a_new_name_written_with_an_escaped_letter_is_heard(tmp_path) -> None:
    (tmp_path / "f.json").write_text('{"task\\u005fid": "' + ONE + '"}')
    assert bn.read_json(tmp_path / "f.json") == {"job_id": ONE}
