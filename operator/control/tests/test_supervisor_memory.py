"""What is remembered, on invented entries: pointers only, once, and gone with the matter."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from control.supervisor_memory import MISS, SAYS_MAX, SHOWN, SIBLING, Entry, Memory
from control.tests.test_supervisor import docx

ONE = Entry(MISS, "m1", "r1", "sha", "P4", "A count was let through.", 1.0)


@pytest.fixture
def memory(tmp_path: Path) -> Memory:
    return Memory(tmp_path / "state")


def test_told_twice_is_kept_once_and_another_place_is_another(memory: Memory) -> None:
    assert memory.add(ONE) and not memory.add(replace(ONE, says="In other words.", at=9.0))
    assert memory.add(replace(ONE, place="P5"))
    assert [e.place for e in memory.entries()] == ["P4", "P5"]


@pytest.mark.parametrize(
    "bad",
    [{"type": "habit"}, {"sha": ""}, {"matter": ""}, {"says": ""}, {"says": "Two\nlines."}, {"says": "x" * (SAYS_MAX + 1)}],
)  # fmt: skip
def test_what_is_no_pointer_and_one_sentence_is_refused(memory: Memory, bad: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        memory.add(replace(ONE, **bad))
    assert memory.entries() == []


def test_many_writers_lose_nothing(memory: Memory) -> None:
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: memory.add(replace(ONE, place=f"P{n}")), range(40)))
    assert len(memory.entries()) == 40


def test_a_matters_entries_go_with_it_and_no_others(memory: Memory) -> None:
    for entry in (ONE, replace(ONE, type=SIBLING), replace(ONE, matter="m2")):
        memory.add(entry)
    assert memory.purge("m1") == 2 and memory.purge("m1") == 0
    assert [e.matter for e in memory.entries()] == ["m2"]
    assert b"m1" not in b"".join(p.read_bytes() for p in memory.folder.iterdir())


def test_a_request_that_ended_leaves_its_misses(memory: Memory) -> None:
    for entry in (ONE, replace(ONE, type=SIBLING), replace(ONE, type=SIBLING, row="r2")):
        memory.add(entry)
    assert memory.close("r1") == 1
    assert [(e.type, e.row) for e in memory.entries()] == [(MISS, "r1"), (SIBLING, "r2")]


def test_a_read_is_shown_this_matters_siblings_and_the_newest_misses(memory: Memory) -> None:
    for n in range(SHOWN + 1):
        memory.add(replace(ONE, place=f"P{n}", says=f"Miss {n}.", at=float(n)))
    for matter, row in (("m1", "r2"), ("m1", "r3"), ("m2", "r4")):
        memory.add(Entry(SIBLING, matter, row, "sha", "", f"Goes with {row}.", 0.0))
    got = memory.shown("m1", "r3")
    assert "Goes with r2." in got and "Goes with r3." not in got and "Goes with r4." not in got
    assert f"Miss {SHOWN}." in got and "Miss 0." not in got


@pytest.mark.parametrize(
    ("now", "places"),
    [
        (docx("One.", "Too.", "Three."), "P2"),
        (docx("One.", "Three."), "P2"),
        (docx("New.", "One.", "Two.", "Three."), ""),
        (docx("Uno.", "Two.", "Tres."), "P1, P3"),
    ],
)
def test_a_version_the_business_changed_is_a_miss_where_it_changed(memory: Memory, now: bytes, places: str) -> None:
    before = docx("One.", "Two.", "Three.")
    assert memory.revised("m1", "r1", before, now, "sha", 2.0)
    assert [(e.type, e.sha, e.place) for e in memory.entries()] == [(MISS, "sha", places)]
    assert "One" not in memory.file.read_text(encoding="utf-8")


def test_the_same_words_saved_again_are_no_miss(memory: Memory) -> None:
    before = docx("One.", "Two.")
    assert not memory.revised("m1", "r1", before, docx("One.", "Two.", comments="<c/>"), "sha", 2.0)
    assert not memory.revised("m1", "r1", b"%PDF", b"%PDF", "sha", 2.0) and memory.entries() == []
    assert memory.revised("m1", "r1", b"%PDF", b"%PDF 2", "sha", 2.0)
