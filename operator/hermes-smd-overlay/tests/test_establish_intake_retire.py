"""The intake's ``firm_retire`` scope: root re-checks a retire before it writes (2026-12-02).

The end-to-end proof (broker verb, this intake, the real applier, the store read
back) is ``operator/workspace_broker/tests/test_rule_retire_by_smd.py``. Here:
the root's own refusals, so the broker's word alone never deletes a rule.
Every value is invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from establish_intake import retire
from establish_intake.intake import _ADJUSTMENT_ID, _SAFE_SEGMENT

KEEP, GONE, OTHER = "a1a1a1a1", "b2b2b2b2", "c3c3c3c3"
SAID = "Answer each request in one plain paragraph."
TWICE = "answer each REQUEST in one plain   paragraph."


def _adj(rule_id: str, text: str = SAID, **reach) -> dict:
    return {
        "id": rule_id,
        "text": text,
        "doc_kinds": ["discovery_response"],
        "at": "2026-11-01T17:00:00Z",
        **reach,
    }


def test_retiring_the_newer_copy_moves_the_survivor_to_its_date_and_place() -> None:
    """r28's S/T/R: S first, T between, R (S again) last; R goes, S stands where R stood."""
    s = _adj(KEEP, at="2026-11-01T17:00:00Z")
    t = _adj(OTHER, "Use the client's full name the first time.", at="2026-11-10T17:00:00Z")
    r = _adj(GONE, TWICE, at="2026-11-20T17:00:00Z")
    kept, notes = retire.drop([s, t, r], GONE, KEEP)
    assert kept == [t, {**s, "at": "2026-11-20T17:00:00Z"}] and kept[0] is t
    assert notes and KEEP in notes[0]
    # The older copy retired: the survivor is left exactly as it was.
    s, r = {**s, "at": r["at"]}, {**r, "at": s["at"]}
    kept, notes = retire.drop([r, t, s], GONE, KEEP)
    assert kept == [t, s] and kept[1] is s and notes == []


def test_a_date_that_cannot_be_read_refuses() -> None:
    kept, notes = retire.drop([_adj(KEEP, at="soon"), _adj(GONE, TWICE)], GONE, KEEP)
    assert kept is None and "cannot be read" in notes[0]


def test_the_duplicate_leaves_and_every_other_rule_stays_as_it_was() -> None:
    keep, gone = _adj(KEEP), _adj(GONE, TWICE, set_types=["form_interrogatories"])
    other = _adj(OTHER, "Use the client's full name the first time.")
    kept, notes = retire.drop([keep, gone, other], GONE, KEEP)
    assert kept == [keep, other] and notes == []
    assert kept[0] is keep  # the survivor is not rewritten


def test_a_duplicate_already_gone_changes_nothing_and_says_so() -> None:
    kept, notes = retire.drop([_adj(KEEP)], GONE, KEEP)
    assert kept == [_adj(KEEP)] and "already gone" in notes[0]


@pytest.mark.parametrize(
    ("keep", "gone"),
    [
        ({"doc_kinds": ["memo"]}, {}),
        ({"set_types": ["form_interrogatories"]}, {}),
        ({"set_types": ["form_interrogatories"]}, {"set_types": ["requests_for_production"]}),
        ({"attorney": "Dana Whitlock"}, {}),
        ({"reader": "court"}, {"reader": "opposing_counsel"}),
        ({"doc_kinds": []}, {}),
        (
            {"doc_kinds": ["as_said"], "scope": "claims"},
            {"doc_kinds": ["as_said"], "scope": "letters"},
        ),
        ({"doc_kinds": ["as_said"]}, {"doc_kinds": ["as_said"], "scope": "letters"}),
    ],
)
def test_a_narrower_survivor_refuses_the_whole_run(keep: dict, gone: dict) -> None:
    kept, notes = retire.drop([_adj(KEEP, **keep), _adj(GONE, **gone)], GONE, KEEP)
    assert kept is None and notes


@pytest.mark.parametrize(
    ("keep_text", "gone"),
    [
        ("Sign every document as the firm.", {"text": "Never write the word Plaintiff."}),
        (SAID, {"text": f"{SAID} Please send us each draft."}),
        (SAID, {"text": f"{SAID} Include our draft too."}),
        (SAID, {"text": f"{SAID} This applies to every response we serve.", "refers_to": SAID}),
    ],
)
def test_two_rules_that_say_different_things_refuse(keep_text: str, gone: dict) -> None:
    kept, notes = retire.drop([_adj(KEEP, keep_text), {**_adj(GONE), **gone}], GONE, KEEP)
    assert kept is None and "does not say what" in notes[0]


def test_only_the_same_words_are_a_duplicate() -> None:
    assert retire.same_words(_adj(GONE, TWICE), _adj(KEEP))
    pointer = _adj(GONE, f"{SAID} Please send us each draft.", refers_to=SAID)
    assert not retire.same_words(pointer, _adj(KEEP))


def test_a_task_stop_the_survivor_would_not_keep_refuses() -> None:
    listed = [{"rule_id": "e5e5e5e5", "set_types": ["requests_for_production"]}]
    gone = _adj(GONE, TWICE, replaces=["e5e5e5e5"])
    kept, notes = retire.drop([_adj(KEEP), gone], GONE, KEEP, listed)
    assert kept is None and "stops jobs" in notes[0]
    listed.append({"rule_id": KEEP, "set_types": ["requests_for_production"]})
    assert retire.drop([_adj(KEEP), gone], GONE, KEEP, listed)[0] == [_adj(KEEP)]


def test_the_drafting_file_is_read_or_the_run_refuses(tmp_path: Path) -> None:
    assert retire.listed_uncoded(str(tmp_path)) == []  # no drafting file
    path = tmp_path / retire.DRAFTING_FIRM_NAME
    path.write_text(
        "rules_without_code:\n  - {rule_id: b2b2b2b2, set_types: [requests_for_production]}\n"
    )
    assert retire.listed_uncoded(str(tmp_path))[0]["rule_id"] == GONE
    path.write_text("rules_without_code: [unclosed")
    with pytest.raises(ValueError, match="cannot be read"):
        retire.listed_uncoded(str(tmp_path))


def test_a_survivor_the_property_does_not_hold_refuses() -> None:
    kept, notes = retire.drop([_adj(GONE)], GONE, KEEP)
    assert kept is None and f"rule {KEEP}" in notes[0]


@pytest.mark.parametrize(
    ("retire_field", "why"),
    [
        ({"id": KEEP, "duplicate_of": KEEP}, "itself"),
        ({"id": "not-an-id"}, "rule ids"),
        ({"retired_by": " "}, "retired_by"),
    ],
)
def test_a_malformed_submission_is_refused(retire_field: dict, why: str) -> None:
    body = {
        "id": GONE,
        "duplicate_of": KEEP,
        "retired_by": "captain@smd.example",
        "at": "2026-12-02T00:00:00Z",
    }
    sub = {"output_class": "work_product", "property": "voice", "retire": {**body, **retire_field}}
    plan, problems = retire.check(sub, _ADJUSTMENT_ID, _SAFE_SEGMENT)
    assert plan is None and any(why in p for p in problems), problems


def test_a_retire_runs_without_compilers() -> None:
    from establish_intake.intake import GATE_FREE_SCOPES

    assert retire.SCOPE in GATE_FREE_SCOPES
