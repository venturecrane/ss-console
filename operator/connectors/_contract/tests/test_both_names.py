"""The names a stored value has been said by, and the one a reader asks for (``records_contract/both_names.py``)."""

from __future__ import annotations

import itertools
import json
import sqlite3

import pytest
from records_contract import both_names as bn

ALERT = {"work_kind": "drafting", "code": "drafting_limit"}
OLDER = {"lane": "drafting", "code": "drafting_limit"}
ONE, TWO = "01J" + "0" * 22 + "A", "01J" + "0" * 22 + "B"


@pytest.mark.parametrize("name", bn.FIELDS)
def test_the_sql_and_the_field_reader_agree_on_every_pair(name: str) -> None:
    """A ``job_id`` that is no ULID is a schedule's, which the SQL hands on and the field reader leaves where it is:
    no task is asked for by one. MUTATION: let the later name win in one of them, or drop the ULID test in one."""
    was = bn.FIELDS[name]
    conn = sqlite3.connect(":memory:")
    values = (ONE, TWO, None, "a word", 7)
    entries = [{}, *({k: v} for k in (name, was) for v in values)]
    entries += [
        dict(zip(order, pair)) for pair in itertools.product(values, values) for order in ((name, was), (was, name))
    ]
    entries += [{**said, "work_kind": "drafting", "code": "x"} for said in entries] if name == bn.SHARED else []
    for said in entries:
        asked = conn.execute(f"SELECT {bn.sql(name, '?1')}", (json.dumps(said),)).fetchone()[0]
        heard = bn.row(said)
        assert asked == (heard.get(name) if heard.get(name) is not None else heard.get(was)), said


def test_an_id_that_is_not_ours_stays_where_it_is() -> None:
    for theirs in ("9f2d3c-runtime", "01j" + "0" * 23, ONE + "A", 5, None):
        assert bn.fields({"task_id": theirs}) == {"task_id": theirs}
        assert bn.row({"task_id": theirs}).get("task_id") is None
    assert bn.fields({"job_id": ONE, "tool": "x"}) == {"task_id": ONE, "tool": "x"}
    both = {"task_id": "9f2d3c-runtime", "job_id": ONE}
    assert bn.row(both) == bn.row(dict(reversed(both.items()))) == {bn.THEIRS: "9f2d3c-runtime", "task_id": ONE}


def test_an_alert_names_what_it_is_about_though_that_is_no_task() -> None:
    """A month's cost limit is told to SMD once, found again by this. MUTATION: hear only a ULID as ours."""
    for was in ({"task_id": "2026-12"}, {"job_id": "2026-12"}):
        assert bn.row(ALERT | was) == bn.row(OLDER | was) == ALERT | {"task_id": "2026-12"}
    assert bn.row(ALERT | {"task_id": "9f2d3c", "job_id": ONE})["task_id"] == ONE


def test_fields_reads_every_depth_and_leaves_the_rest() -> None:
    said = {"tasks": [{"lane": "demand", "revise": {"prior_job_id": ONE}}], "words": "lane", "n": 1}
    assert bn.fields(said) == {
        "tasks": [{"work_kind": "demand", "revise": {"prior_task_id": ONE}}],
        "words": "lane",
        "n": 1,
    }
    assert [bn.fields(x) for x in ("lane", None, 3)] == ["lane", None, 3]


def test_a_common_word_is_a_name_only_in_a_tasks_own_file() -> None:
    assert bn.fields({"job": ONE}) == {"job": ONE}
    assert bn.file_fields({"job": ONE, "job_cap_usd": 4.0}) == {"task": ONE, "task_cap_usd": 4.0}


def test_a_word_is_heard_whole_or_before_its_colon() -> None:
    assert bn.heard("drafting_job:x:1") == "drafting_task:x:1"
    assert bn.heard("handover_covered:x") == "handed_covered:x"
    for as_it_is in ("", "drafting_task:x", "drafting_jobs", "other: drafting_job", "handed_over"):
        assert bn.heard(as_it_is) == as_it_is
    for word, was in bn.WORDS.items():
        assert (bn.heard(word), bn.heard(was), bn.spellings(word)) == (word, word, (word, was))
    assert bn.spellings("records_not_handed") == ("records_not_handed",) * 2


def test_a_row_hears_its_fields_and_the_words_they_say() -> None:
    said = {"job_id": ONE, "kind": "drafting_job_stopped", "reason": "job_stopped", "detail": "job_stopped"}
    assert bn.row(said) == {
        "task_id": ONE,
        "kind": "drafting_task_stopped",
        "reason": "task_stopped",
        "detail": "job_stopped",
    }


def test_a_request_to_the_broker_is_heard_by_either_name() -> None:
    """MUTATION: hand the request on as it came, and a workspace released before its seat is refused."""
    assert bn.asked({"action": "x", "exclude_job_id": ONE, "envelope": {"lane": "demand"}}) == {
        "action": "x",
        "exclude_task_id": ONE,
        "envelope": {"work_kind": "demand"},
    }
    assert bn.asked({"for_job": {"kind": "note_job", "job_id": ONE}})["for_task"]["task_id"] == ONE
    assert bn.asked({"lane": "alerts"}) == {"lane": "alerts", "work_kind": "alerts"}  # a send's authored route
    assert bn.asked(["not", "a request"]) == ["not", "a request"]


def test_the_hand_over_switch_is_heard_by_either_key() -> None:
    assert bn.switch({"handover_reasons": ["request"]}, "handed_reasons") == ["request"]
    assert bn.switch({"handover_options": ["tasks"], "handed_options": []}, "handed_options") == []
    assert bn.switch({}, "handed_options") is None


#: What a program may hold: ours, another's id beside or in place of it, nothing said, and names inside names.
HELD = [
    {name: v} | extra
    for name in bn.FIELDS
    for v in (ONE, "drafting", "", None, 7, {"task_id": TWO}, [{"work_kind": "demand", "prior_task": TWO}])
    for extra in ({}, {"tool": "x"}, {"kind": "note_task", "reason": "task_stopped"})
]


def _spoken(said: object) -> object:
    """Without the fields that say nothing: a reader asks with ``get``."""
    return {k: v for k, v in said.items() if v is not None} if isinstance(said, dict) else said


@pytest.mark.parametrize("held", HELD, ids=map(str, range(len(HELD))))
def test_what_is_stored_reads_back_as_it_was_held(held: dict) -> None:
    """MUTATION: rename a field on its way in or out of the store."""
    assert _spoken(bn.fields(bn.stored(held))) == _spoken(held)
    if held.get("task_id") is None or bn.row(held).get("task_id") is not None:
        assert _spoken(bn.row(bn.stored_row(held))) == _spoken(held)
    assert bn.stored(bn.stored(held)) == bn.stored(held)


def test_what_is_held_by_the_name_before_is_stored_by_todays() -> None:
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


@pytest.mark.parametrize("word", sorted(bn.WORDS))
def test_a_word_asked_for_by_either_name_is_looked_for_by_both(word: str) -> None:
    """MUTATION: hand the word back as it was asked, and one asked by the name before misses all that is stored today."""
    was = bn.WORDS[word]
    assert bn.spellings(word) == bn.spellings(was) == (word, was)
    assert bn.spellings(f"{was}:x:1") == (f"{word}:x:1", f"{was}:x:1")


def test_an_alert_about_no_one_task_is_stored_by_the_name_before() -> None:
    """The release before hears only a ULID as ours. MUTATION: store it by today's name, and it alerts SMD again."""
    alert = ALERT | {"task_id": "month"}
    raw = json.dumps(ALERT | {"job_id": "month"})
    assert json.dumps(bn.stored_row(alert)) == bn.stored_json(alert) == bn.stored_text(json.dumps(alert)) == raw
    assert bn.row(json.loads(raw)) == alert
    assert bn.stored_row(ALERT | {"task_id": ONE}) == ALERT | {"task_id": ONE}
    assert bn.stored_row({"task_id": "9f2d3c"}) == {"task_id": "9f2d3c"}  # the runtime's own


@pytest.mark.parametrize(
    "said",
    [
        {"task_id": ONE, "plan": [{"id": "lane", "n": None}, {"work_kind": None}]},
        {"task_id": ONE, "plan": [{"deep": [{"lane_key": "demand"}]}]},
        {"words": 'they wrote "job_id" here', "job_id": TWO},
        [{"job_id": ONE}, 3, None],
        {},
        "a word",
    ],
)
def test_a_file_read_without_the_walk_says_what_the_walk_says(said: object, tmp_path) -> None:
    """MUTATION: look for the names before at the top of the file only, and the deep one is not heard."""
    (tmp_path / "f.json").write_text(json.dumps(said, indent=1))
    assert bn.read_json(tmp_path / "f.json") == bn.fields(said)


def test_a_file_with_none_of_the_names_before_is_not_walked(tmp_path, monkeypatch) -> None:
    (tmp_path / "f.json").write_text(json.dumps({"task_id": ONE, "cursor": [{"id": "a"}] * 3}))
    monkeypatch.setattr(bn, "fields", lambda said: pytest.fail("walked"))
    assert bn.read_json(tmp_path / "f.json")["task_id"] == ONE


def test_a_name_before_written_with_an_escaped_letter_is_heard(tmp_path) -> None:
    (tmp_path / "f.json").write_text('{"job\\u005fid": "' + ONE + '"}')
    assert bn.read_json(tmp_path / "f.json") == {"task_id": ONE}
