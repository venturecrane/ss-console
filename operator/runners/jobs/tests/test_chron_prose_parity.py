"""The visit-facts method's prose writer (packs/law_ca/chronology/visit_prose.py) reads and asks as the old
route's did (jobs/stages/compose_visits.py, compose_facts.py, assemble_visits.py), on made-up answers. Delete
this file when the old route is removed.

The pack may not import the old route; this test may. The brief is the old writer's prompt as the firm's
settings filled it (the map prompt with its visit lines, the include and full forms, which are what a firm
with neither setting has), word for word, its heading menu and incident word left for the firm's form.
Every value here is invented.
"""

from __future__ import annotations

import pytest

from jobs import wording
from jobs.medchron import prompts
from jobs.medchron.visits import packets as OLD_K
from jobs.stages import assemble_visits as OLD_AV, compose_visits as OLD_CV
from packs.law_ca.chronology import common, visit_prose as VP

ONE = (
    "## ENTRIES\n03/04/2025\nNorthgate | History\n\nNeck pain after a collision. (FILE: a.pdf, p. 1)\n\n"
    "## INDEX\n2025-03-04 | Northgate | -- | a.pdf\n"
)
TWO = ONE.replace(
    "\n\n## INDEX", "\n\n03/05/2025 (as written)\nNorthgate | Exam\n\nTender. (FILE: a.pdf, p. 2)\n\n## INDEX"
)
NONE = "## ENTRIES\nnone in this chunk\n\n## INDEX\n"
ANSWERS = [ONE, TWO, NONE, "no blocks at all", ONE.replace("## ENTRIES", "##ENTRIES")]


class _Cfg:
    admin_pages, entry_detail = "include", "full"

    def get(self, section: str, key: str, default: object = None) -> object:
        return [VP.MENU] if (section, key) == ("format", "subsections") else default


@pytest.mark.parametrize("answer", ANSWERS)
def test_the_entries_of_an_answer_are_read_as_the_old_route_read_them(answer: str) -> None:
    assert VP.entry_count(answer) == OLD_K.entry_count(answer)
    assert VP.entries_of(answer) == OLD_CV.entries_of(answer)


@pytest.mark.parametrize("label", ["NORTHGATE MEDICAL CENTER", ""])
def test_the_date_and_facility_lines_are_written_again_as_the_old_route_wrote_them(label: str) -> None:
    for text in (OLD_CV.entries_of(ONE)[0], OLD_CV.entries_of(TWO)[1]):
        old = {"text": text, "provider": "Northgate"}
        OLD_AV._rewrite(old, "2025-03-04", label)
        assert VP.rewrite(text, "2025-03-04", label, "Date not stated") == old["text"]


def test_a_later_part_is_asked_with_the_entry_so_far_in_the_old_routes_words() -> None:
    assert VP.SO_FAR == OLD_CV.SO_FAR


def test_the_brief_is_the_old_writers_prompt_word_for_word(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(wording.ALL, "SUBJECT_INCIDENT", VP.INCIDENT)  # left for the firm's form, as the menu is
    old = OLD_CV.system_prompt(prompts.load("map-system", _Cfg())).strip()
    assert old in common.brief("prose", "v4")
    filled = VP.brief("v4", ["Findings", "Diagnoses"], "the accident")
    # The menu is a JSON list, each heading one quoted string: a firm heading can hold a slash.
    assert VP.MENU not in filled and VP.INCIDENT not in filled and '["Findings", "Diagnoses"]' in filled
