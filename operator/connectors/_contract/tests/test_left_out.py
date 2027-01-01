"""What a document leaves out of the Library paper it was started from, and what the note says of it. All invented."""

from __future__ import annotations

import io
import random
import zipfile
from pathlib import Path

import pytest

from records_contract import left_out

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
THINGS = ["ladder", "scaffold", "harness", "warehouse lease", "forklift log", "training binder", "shift roster",
          "incident photograph", "repair invoice", "safety poster", "visitor register", "camera footage"]  # fmt: skip
ITEMS = [f"Produce every document that mentions the {thing}." for thing in THINGS]
HEAD = ["COUNTY COURT OF WREN", "Requests to the other side", "Answer each one separately and in full."]
LISTED = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'


def paper(*paragraphs: str, look: str = "") -> bytes:
    body = "".join(f"<w:p>{look}<w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
    return out.getvalue()


def numbered(items: list[str]) -> list[str]:
    return HEAD + [x for n, item in enumerate(items, 1) for x in (f"REQUEST NO. {n}:", item)]


class Work:
    def __init__(self, root: Path) -> None:
        self.home, self.dir = root / "home", root / "work"
        self.dir.mkdir()
        self.at = self.dir / "Set One.docx"

    def laid(self, data: bytes, at: str = "library/requests/examples/example - any set - firm - 1.docx") -> None:
        (self.home / at).parent.mkdir(parents=True, exist_ok=True)
        (self.home / at).write_bytes(data)

    def owed(self, data: bytes, note: str = "", **more: str) -> list[str]:
        self.at.write_bytes(data)
        (self.dir / left_out.NOTE).write_text(note)
        said = left_out.owed({"path": str(self.at), **more}, self.home, self.dir)
        return [x.partition("word for word: ")[2] or x.partition(f"{self.at}: ")[2] for x in said]


@pytest.fixture
def work(tmp_path: Path) -> Work:
    return Work(tmp_path)


KEPT = [x for n, x in enumerate(ITEMS) if n not in (1, 5, 6)]


def test_each_item_dropped_and_not_named_is_listed_with_its_place_and_words(work: Work) -> None:
    """The labels after it only move up, so they say nothing. FALSIFIER: compare them with their numbers."""
    work.laid(paper(*numbered(ITEMS)))
    assert work.owed(paper(*numbered(KEPT))) == [f"body {5 + 2 * n}: {ITEMS[n]}" for n in (1, 5, 6)]


@pytest.mark.parametrize(
    "note",
    [
        "## Left out\n\nbody 7: no scaffold here\nbody 15-17: nobody was trained or on a shift",
        "- **body 7-17**: none of it is about this matter",
        "* `Body 7, 15 and 17` of Set One: not this matter",
        "| body 7 to 17 | not this matter |",
        "body 7; body 15 – 17 — not this matter",
        "1. body 7-17: not this matter",
        "body 7-17 (requests 2 to 7): not this matter",
        "body 7-17 (requests 2 to 7) of Set One: not this matter",
    ],
)
def test_a_line_for_a_place_or_a_run_of_places_settles_it(work: Work, note: str) -> None:
    work.laid(paper(*numbered(ITEMS)))
    assert work.owed(paper(*numbered(KEPT)), note) == []


@pytest.mark.parametrize("note", ["body 7-17:", "body 7-17", "header 7-17: not this matter", "I left out body 7-17",
                                  "body 7-17 of Set Two: not this matter", "body 8-14: not this matter"])  # fmt: skip
def test_a_line_with_no_reason_or_for_another_place_or_document_settles_nothing(work: Work, note: str) -> None:
    work.laid(paper(*numbered(ITEMS)))
    assert len(work.owed(paper(*numbered(KEPT)), note)) == 3


THIRDS = ("Produce all documents about the {}.", "Produce every message that mentions the {} on the premises.",
          "Produce all upkeep records for the {} for the five years before the incident.")  # fmt: skip
MANY = [THIRDS[n % 3].format(f"{first} {last}") for n, (first, last) in enumerate(
    (a, b) for a in ("green", "spare", "rear", "leased", "broken", "upper") for b in
    ("kiln", "hoist", "trailer", "gutter", "boiler", "conveyor", "pallet", "crane", "helmet", "fuse"))]  # fmt: skip


NEW = [f"Hand over the {x}." for x in ("ferry timetable", "harbor chart", "tide table", "crew list", "fog signal book",
       "passenger manifest", "dive record", "lifeboat drill sheet", "sonar trace", "pilot ticket")]  # fmt: skip
WAYS = {
    "a label of its own": "REQUEST NO. {n}:\n{x}",
    "a label before it": "REQUEST FOR PRODUCTION OF DOCUMENTS NO. {n}: {x}",
    "a number before it": "{n}. {x}",
    "a number in brackets": "({n}) {x}",
    "a number of two parts": "2.{n} {x}",
    "a number with a dash": "{n} - {x}",
    "Word's own": "{x}",
}


def as_set(way: str, items: list[str]) -> bytes:
    said = [line for n, x in enumerate(items, 1) for line in WAYS[way].format(n=n, x=x).splitlines()]
    return paper(*HEAD, *said, look=LISTED if way == "Word's own" else "")


def dropped(work: Work, way: str, seed: int, new: list[str], at: int) -> tuple[list[str], list[str]]:
    """Nine of the sixty, and what is listed where they are left out and ``new`` is written in before item ``at``."""
    drop = sorted(random.Random(seed).sample(range(len(MANY)), 9))
    kept = [x for n, x in enumerate(MANY) if n not in drop]
    work.laid(as_set(way, MANY))
    return [MANY[n] for n in drop], work.owed(as_set(way, [*kept[:at], *new, *kept[at:]]))


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("way", WAYS)
def test_just_the_items_dropped_from_a_long_set_are_listed_however_it_is_numbered(
    work: Work, way: str, seed: int
) -> None:
    """A number typed in the item's own paragraph makes the next item, renumbered, look like this one corrected.
    FALSIFIER: count only what the comparison calls left out."""
    drop, said = dropped(work, way, seed, [], 0)
    assert len(said) == 9 and all(x.endswith(item) for x, item in zip(said, drop, strict=True))


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("many", [1, 9, 10])
@pytest.mark.parametrize("at", [25, 51], ids=["in the middle", "at the end"])
@pytest.mark.parametrize("way", [way for way in WAYS if way != "a number with a dash"])
def test_new_items_written_elsewhere_hide_none_that_was_dropped(
    work: Work, way: str, at: int, many: int, seed: int
) -> None:
    """FALSIFIER: compare the items with their numbers. All after the first drop is then one changed stretch, and what is
    new anywhere in it makes up for what is gone."""
    drop, said = dropped(work, way, seed, NEW[:many], at)
    beside = MANY[-1] in drop and at == 51  # the new stands in that one's own place
    assert len(said) == 9 - beside and all(any(x.endswith(item) for item in drop) for x in said)


def test_a_set_put_in_a_new_order_is_still_known_as_the_librarys_and_no_kept_item_is_listed(work: Work) -> None:
    """FALSIFIER: look for the paper it was started from with the numbers aside too: items this alike are then no sign."""
    order = random.Random(7)
    acts = ("sale", "repair", "rental", "inspection", "theft", "paint")
    things = ("van", "truck", "boat", "sled", "barge", "tram", "cart", "dray", "skiff", "lorry")
    near = [f"Produce all documents that relate in any way to the {a} of the {b}." for a in acts for b in things]
    drop = set(order.sample(near, 9))
    kept = [x for x in near if x not in drop]
    work.laid(as_set("a number before it", near))
    said = work.owed(as_set("a number before it", order.sample(kept, len(kept))))
    assert said and all(any(x.endswith(item) for item in drop) for x in said)


@pytest.mark.parametrize("at", [0, 4, 12])
@pytest.mark.parametrize("way", ["Section {n}. {x}", "{n}. {x}", "1.{n} {x}", "({n}) {x}"])
def test_a_contract_with_two_clauses_added_and_none_dropped_owes_nothing(work: Work, way: str, at: int) -> None:
    def clauses(those: list[str]) -> bytes:
        return paper(*HEAD, *(way.format(n=n, x=x) for n, x in enumerate(those, 1)), "Sam Teal")

    each = [f"The buyer pays for the {x} before 9 March." for x in THINGS]
    work.laid(clauses(each))
    assert (
        work.owed(clauses([*each[:at], "The seller hands over all keys.", "Neither may assign this.", *each[at:]]))
        == []
    )


LETTER = ["Dear Avery Quill:", "Re: the third of January", "We represent Rowan Pike.", "A ladder slipped at the mill.",
          "He was treated at Wren Hospital.", "His bills come to 4,000.", "Please send the policy limits.",
          "Please keep all evidence.", "Call me with any question.", "Sincerely,", "Sam Teal"]  # fmt: skip


def test_a_letter_with_this_matters_own_facts_in_place_of_the_samples_owes_nothing(work: Work) -> None:
    """FALSIFIER: list whatever words are gone, however much stands in their place."""
    work.laid(paper(*LETTER))
    facts = ["Dear Jo Finch:", "Re: the ninth of March", "We act for Lee Heron.", "A bus struck her bicycle on Harbor Road.",
             "She had two operations at Gull Clinic.", "A therapist still sees her.", "All charges are 61,000."]  # fmt: skip
    assert work.owed(paper(*facts, *LETTER[6:])) == []


def test_a_brief_with_more_facts_than_the_sample_had_owes_nothing(work: Work) -> None:
    rules = [f"The rule on {n} {x[8:]}" for n, x in enumerate(MANY[:40])]
    work.laid(paper(*(f"alpha{chr(97 + n % 26)} beta{chr(97 + n // 26)} rose" for n in range(32)), *rules))
    assert work.owed(paper(*(f"zeta{chr(97 + n % 26)} omega{chr(97 + n // 26)} fell" for n in range(40)), *rules)) == []


def test_items_numbered_by_word_itself_are_found_the_same(work: Work) -> None:
    """No number is typed anywhere: the place is the paragraph's."""
    work.laid(paper(*HEAD, *ITEMS, look=LISTED))
    now = paper(*HEAD, *KEPT, look=LISTED)
    assert work.owed(now) == [f"body {4 + n}: {ITEMS[n]}" for n in (1, 5, 6)]
    assert work.owed(now, "body 5: no scaffold\nbody 9-10: nobody was trained") == []


def test_a_document_with_every_item_kept_or_corrected_owes_nothing(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS), "January the third", "Avery Quill"))
    now = [x.replace("Produce every document", "Produce each document") for x in numbered(ITEMS)]
    assert work.owed(paper(*now, "9 March", "Rowan Pike")) == []


def test_only_labels_renumbered_owe_nothing(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS), "REQUEST NO. 13:", "REQUEST NO. 14:"))
    assert work.owed(paper(*numbered(ITEMS))) == []


def test_a_paragraph_kept_in_pieces_owes_nothing(work: Work) -> None:
    pieces = ["Bring the green folder.", "Carry seven umbrellas.", "Leave by the north gate.", "Telephone at noon."]
    work.laid(paper(*HEAD, " ".join(pieces), *ITEMS))
    assert work.owed(paper(*HEAD, *pieces, *ITEMS)) == []


@pytest.mark.parametrize(("limit", "room"), [("31/35", "4"), ("LIMIT", ""), ("35/35", ""), ("36/35", "")])
def test_room_under_a_limit_the_worker_gave_is_worked_out(work: Work, limit: str, room: str) -> None:
    work.laid(paper(*numbered(ITEMS)))
    said = work.owed(paper(*numbered(KEPT)), f"body 7-17: LIMIT {limit}, the rule in the note")
    assert [x.partition(" more under")[0] for x in said] == ([f"room for {room}"] if room else [])


ROOM = "body 7-17: LIMIT 31/35, the rule in the note"


@pytest.mark.parametrize(
    ("note", "asked"),
    [
        (f"{ROOM}; none of them is about this matter", 0),
        (f"{ROOM}\nbody 7: no scaffold\nbody 15-17: nobody was trained", 0),
        (f"{ROOM}\nbody 7: no scaffold", 1),
        (f"{ROOM};", 1),
    ],
)
def test_room_under_a_limit_is_settled_by_a_reason_for_each_place_out(work: Work, note: str, asked: int) -> None:
    """FALSIFIER: ask for as long as there is room, and what fits no matter can never be left out."""
    work.laid(paper(*numbered(ITEMS)))
    said = work.owed(paper(*numbered(KEPT)), note)
    assert len(said) == asked and all(x.startswith("room for 4 more") for x in said)


def test_the_checker_is_not_told_a_line_is_missing_that_is_there(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS)))
    work.owed(paper(*numbered(KEPT)), ROOM)
    (said,) = left_out.owed({"path": str(work.at)}, work.home, work.dir)
    assert "no line" not in said and said.startswith(f"{work.at}: room for 4 more")


def test_a_limit_for_another_paper_asks_nothing_of_this_one(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS)))
    assert work.owed(paper(*numbered(ITEMS)), "body 7-17: LIMIT 31/35") == []


@pytest.mark.parametrize("two", ["2", "10"])
@pytest.mark.parametrize("name", ["Set {}", "Quill - Requests - Set {}"])
def test_two_documents_of_one_request_are_told_apart_by_their_names(work: Work, name: str, two: str) -> None:
    one, two = name.format(1), name.format(two)
    work.at = work.dir / f"{one}.docx"
    work.laid(paper(*numbered(ITEMS)))
    assert work.owed(paper(*numbered(KEPT)), f"body 7-17 of {one}.docx: not this matter") == []
    assert len(work.owed(paper(*numbered(KEPT)), f"body 7-17 of {two}: not this matter")) == 3
    assert len(work.owed(paper(*numbered(KEPT)), f"body 7-17 of {one}:")) == 3, "no reason"


def test_nothing_is_said_of_a_new_version_or_of_a_file_that_is_no_word_file(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS)))
    assert work.owed(paper(*numbered(KEPT)), file_id="file-1") == []
    assert work.owed(b"%PDF-1.7 an invented paper") == [] == work.owed(b"")


def test_nothing_is_said_where_it_was_started_from_no_laid_paper(work: Work) -> None:
    assert work.owed(paper(*numbered(KEPT))) == []
    work.laid(paper("Nothing alike.", "At all.", "Not one line."))
    assert work.owed(paper(*numbered(KEPT))) == []


@pytest.mark.parametrize("at", ["recipe/run-1/filed/Made.docx", "case-files/as-fetched/file-9 Set Zero.docx"])
def test_what_was_made_from_a_ready_made_run_or_the_clients_own_paper_is_not_held_to_the_library(
    work: Work, at: str
) -> None:
    """FALSIFIER: look in the Library alone, and a run's paper is held to the example it is nearest to."""
    work.laid(paper(*numbered(ITEMS)))
    work.laid(paper(*numbered(KEPT), "One more line."), at)
    assert work.owed(paper(*numbered(KEPT), "One more line.")) == []


def test_a_laid_paper_that_cannot_be_compared_stops_nothing(work: Work, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise ValueError

    work.laid(paper(*numbered(ITEMS)))
    monkeypatch.setattr(left_out, "made_from", broken)
    assert work.owed(paper(*numbered(KEPT))) == []


@pytest.mark.parametrize("absurd", [f"body {'9' * 5000}: no", None], ids=["a number past reading", "a folder"])
def test_a_note_that_cannot_be_read_stops_nothing(work: Work, absurd: str | None) -> None:
    """FALSIFIER: read it outside the try, and the request ends with SMD."""
    work.laid(paper(*numbered(ITEMS)))
    work.at.write_bytes(paper(*numbered(KEPT)))
    note = work.dir / left_out.NOTE
    note.write_text(absurd) if absurd else note.mkdir()
    assert left_out.owed({"path": str(work.at)}, work.home, work.dir) == []
    assert left_out.asks([{"path": str(work.at)}], work.home, work.dir) == []


@pytest.mark.parametrize("documents", [1, 12, 60])
def test_what_an_agent_is_told_stays_under_one_arguments_size_however_much_was_dropped(
    work: Work, documents: int
) -> None:
    """The words of a step are one argument of a command. FALSIFIER: hold each document to a size, and not them all."""
    long = [f"{n} {chr(97 + n % 26) * 9}{chr(97 + n // 26) * 5} " + "and só on " * 20 for n in range(300)]
    work.laid(paper(*ITEMS, *long))
    files = [work.dir / f"Set {n}.docx" for n in range(documents)]
    for at in files:
        at.write_bytes(paper(*ITEMS))
    told = left_out.asks([{"path": str(at)} for at in files], work.home, work.dir)
    assert len("\n".join(told).encode()) < 45_000 and "run `left`" in told[-1].splitlines()[-1]
    assert documents == 60 or [str(at) in x for at, x in zip(files, told, strict=True)] == [True] * documents


def test_a_paper_handed_back_for_each_of_its_folders_is_told_of_once(work: Work) -> None:
    """FALSIFIER: go entry by entry, and the same places are told once for every folder."""
    work.laid(paper(*numbered(ITEMS)))
    work.at.write_bytes(paper(*numbered(KEPT)))
    files = [{"path": str(work.at), "folder_name": folder} for folder in ("Drafts", "Served", "Work")]
    assert len(left_out.asks(files, work.home, work.dir)) == 1


def test_the_verb_shows_it_all_and_which_lines_of_the_note_it_could_not_read(work: Work) -> None:
    work.laid(paper(*numbered(ITEMS)))
    work.at.write_bytes(paper(*numbered(KEPT)))
    note, said = work.dir / left_out.NOTE, list[str]()
    note.write_text(
        "body 1 is from the file\n## Left out\nbody 7: no scaffold\nparagraphs 15 to 17: nobody was trained"
    )
    assert left_out.tell(work.home, str(work.at), said.append)
    assert [x.partition(":")[0] for x in said[0].splitlines()[1:]] == ["body 15", "body 17"]
    assert said[1].splitlines()[1:] == ["paragraphs 15 to 17: nobody was trained"]
    note.write_text("body 7-17: not this matter")
    assert left_out.tell(work.home, str(work.at), said.append) and len(said) == 3 and "body" not in said[2]
    assert not left_out.tell(work.home, str(work.dir / "none.docx"), said.append)


def test_the_verb_reads_the_requests_note_for_a_document_in_a_folder_of_it(work: Work) -> None:
    """FALSIFIER: look for the note beside the document."""
    folder = work.dir / f"handover-{work.home.name}"
    (folder / "final").mkdir(parents=True)
    work.laid(paper(*numbered(ITEMS)))
    at, said = folder / "final" / "Set One.docx", list[str]()
    at.write_bytes(paper(*numbered(KEPT)))
    (folder / left_out.NOTE).write_text("body 7-17: not this matter")
    assert left_out.tell(work.home, str(at), said.append) and "body" not in said[0]
