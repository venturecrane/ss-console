"""Same-fact rows judged in small groups: candidates, question, verify. $0.

Every name, word and number here is invented; the model is a scripted ask.
"""

from __future__ import annotations

import json

from jobs.medchron.visits import facts_same as FS
from jobs.medchron.visits.facts_merge import Row

A, B, C = ("f1", "ed-a.pdf", 1), ("f2", "ed-b.pdf", 4), ("f3", "ed-c.pdf", 9)


def row(fact: str, cat: str = "vital", id: str = "r", cites: tuple = (A,), neg: bool = False, **key: str) -> Row:
    return Row(id, cat, fact, neg, cites, **key)


def facts(groups: list[list[Row]]) -> list[list[str]]:
    return [[r.fact for r in g] for g in groups]


# ---- candidates ---------------------------------------------------------------------
def test_two_prints_of_one_reading_are_candidates() -> None:
    a, b = row("Pulse 92 at triage"), row("Heart rate 92 in nursing note")
    assert facts(FS.groups([a, b])) == [[a.fact, b.fact]]


def test_each_exclusion_keeps_rows_out_of_a_group() -> None:
    base = row("Pulse 92 at triage")
    other = [
        row("Pulse 92 at triage", cat="medication"),  # another category group
        row("Pulse 92 at triage", neg=True),  # another polarity
        row("Pulse 92 left radial"),  # another side
        row("Pulse 104 at triage"),  # numbers differ
        row("Pulse 92 at triage", when="14:10"),  # paired with a when that differs, below
        row("Ambulates with a cane"),  # no strong token shared
    ]
    assert FS.candidate(base, row("Pulse at triage")), "control: one side without numbers"
    for o in other[:4]:
        assert not FS.candidate(base, o), o
    assert not FS.candidate(row("Pulse 92 at triage", when="13:00"), other[4])
    assert not FS.candidate(base, other[5])
    assert not FS.candidate(row("Pain", cat="exam"), row("Pain of the neck", cat="exam")), "a WEAK word alone"
    assert FS.candidate(row("Discharged home", "plan"), row("Disposition: home with family", "plan")), "care group"
    assert FS.candidate(row("Ambulates with a cane", "exam"), row("Gait with a cane", "vital")), "exam + vital"


def test_groups_are_capped_at_nine_and_lone_rows_dropped() -> None:
    names = "alpha bravo delta echo golf hotel india juliet kilo lima mike oscar papa quebec romeo sierra tango victor"
    rows = [row(f"Pulse 92 note {w}", id=w) for w in [*names.split(), "whiskey", "yankee"]]
    gs = FS.groups([*rows, row("Ambulates with a cane")])
    assert gs and all(2 <= len(g) <= 9 for g in gs)
    assert sum(map(len, gs)) >= 18 and all("cane" not in r.fact for g in gs for r in g)


# ---- question -----------------------------------------------------------------------
def test_the_question_lists_short_ids_with_value_time_and_absence() -> None:
    q = FS.question([row("Pulse 92", value="92", when="14:10"), row("No chest pain", "exam", neg=True)])
    assert "R1 | vital | Pulse 92 | value: 92 | time: 14:10" in q and "R2 | exam | ABSENT: No chest pain" in q
    assert "THE SAME FACT" in FS.SYSTEM and "[]" in FS.SYSTEM


# ---- apply and verify ---------------------------------------------------------------
def test_a_correct_answer_merges_into_the_fullest_with_every_cite() -> None:
    a = row("Pulse 92", id="short", cites=(A,))
    b = row("Heart rate 92 regular in the nursing note", id="full", cites=(B,))
    c = row("Ambulates with a cane", "exam", id="other", cites=(C,))
    out, stats = FS.apply([a, c, b], [a, b], '[["R1", "R2"]]')
    assert [r.id for r in out] == ["full", "other"] and out[0].cites == (A, B)
    assert stats["sets_applied"] == 1 and stats["rows_merged"] == 1 and stats["sets_refused"] == 0


def test_a_wrong_answer_is_refused_whole() -> None:
    bad = [
        (row("Pulse 92"), row("Pulse 104 recheck")),
        (row("Chest pain"), row("Chest pain denied", neg=True)),
        (row("Tenderness left wrist", "exam"), row("Tenderness right wrist", "exam")),
        (row("CT of the head ordered", "plan"), row("CT of the head without bleed", "result")),
        (row("Pulse 92", when="14:10"), row("Pulse 92 recheck", when="15:30")),
        (row("Pulse 92"), row("Pulse taken at the elbow crease")),
    ]
    for a, b in bad:
        out, stats = FS.apply([a, b], [a, b], '[["R1", "R2"]]')
        assert len(out) == 2 and stats["sets_refused"] == 1, (a.fact, b.fact)
    a, b, c = row("Pulse 92"), row("Pulse 92 at triage"), row("Pulse 104")
    out, stats = FS.apply([a, b, c], [a, b, c], '[["R1", "R2", "R3"]]')
    assert len(out) == 3 and stats == {"sets_applied": 0, "sets_refused": 1, "rows_merged": 0, "answers_unreadable": 0}


def test_a_number_free_row_joins_only_when_its_words_are_inside() -> None:
    a, b = row("Pulse at triage"), row("Pulse 92 at triage")
    assert len(FS.apply([a, b], [a, b], '[["R1", "R2"]]')[0]) == 1


def test_garbage_unknown_ids_and_reused_ids_are_refused_without_error() -> None:
    a, b, c = row("Pulse 92"), row("Pulse 92 at triage"), row("Pulse 92 seated")
    for answer in ["not json", "", "{}", '{"same": 3}', "[1, 2]", '[["R1"]]', '[["R1", "R9"]]', '[["R1", "R1"]]']:
        out, stats = FS.apply([a, b, c], [a, b, c], answer)
        assert len(out) == 3 and stats["sets_applied"] == 0, answer
    out, stats = FS.apply([a, b, c], [a, b, c], '[["R1", "R2"], ["R2", "R3"]]')
    assert len(out) == 2 and (stats["sets_applied"], stats["sets_refused"]) == (1, 1)
    assert FS.apply([a, b], [a, b], "nope")[1]["answers_unreadable"] == 1
    assert len(FS.apply([a, b], [a, b], '```json\n{"same": [["r1", "R2"]]}\n```')[0]) == 1, "fenced and lowercase"


def test_an_empty_answer_changes_nothing() -> None:
    a, b = row("Pulse 92"), row("Pulse 92 at triage")
    out, stats = FS.apply([a, b], [a, b], "[]")
    assert out == [a, b] and stats["sets_applied"] == stats["sets_refused"] == 0


# ---- same_pass ----------------------------------------------------------------------
def test_no_candidates_means_no_calls() -> None:
    calls: list[str] = []
    rows = [row("Pulse 92"), row("Ambulates with a cane", "exam"), row("Zentrafan 10 mg", "medication")]
    out, stats = FS.same_pass(rows, lambda s, u: calls.append(u) or "[]")
    assert calls == [] and out == rows and stats["groups"] == 0 and stats["asks"] == 0


def test_the_pass_asks_each_group_once_and_applies_what_verifies() -> None:
    rows = [
        row("Pulse 92", id="p1", cites=(A,)),
        row("Discharged home", "plan", id="d1", cites=(A,)),
        row("Heart rate 92 regular", id="p2", cites=(B,)),
        row("Disposition home with family", "plan", id="d2", cites=(C,)),
    ]
    asked: list[tuple[str, str]] = []

    def ask(system: str, user: str) -> str:
        asked.append((system, user))
        return json.dumps([["R1", "R2"]])

    out, stats = FS.same_pass(rows, ask)
    assert len(asked) == 2 and all(s == FS.SYSTEM for s, _ in asked)
    assert [r.id for r in out] == ["p2", "d2"] and out[0].cites == (A, B) and out[1].cites == (A, C)
    assert stats["groups"] == 2 and stats["rows_in_groups"] == 4 and stats["sets_applied"] == 2
