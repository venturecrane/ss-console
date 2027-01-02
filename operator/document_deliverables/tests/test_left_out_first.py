"""What a new document leaves out of its Library paper is accounted for before the Checker reads it: sent back once by
code, then only listed, and never what stops a save. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from document_deliverables import tool
from document_deliverables.coordinator import thread
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_strip import office

__all__ = ["own"]  # the fixture
ITEMS = [f"Tell us who last used the {thing}." for thing in ("ladder", "kiln", "forklift", "compressor", "hoist")]
DROPPED = "body 2: Tell us who last used the kiln."


def paper(items: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in items)
    return office(f"<w:document><w:body>{body}</w:body></w:document>")


@pytest.fixture
def held(own: Stand) -> Stand:
    thread.whole(
        own.row_home / "library" / "questions" / "examples" / "example - any set - firm - 1.docx", paper(ITEMS)
    )
    return own


def hands(own: Stand, note: str = "", items: list[str] | None = None) -> Callable[[], None]:
    def works() -> None:
        path = Path(own.work("Questions.docx"))
        path.write_bytes(paper(items or [ITEMS[0], *ITEMS[2:]]))
        (own.rec.work / "sources.md").write_text(note)
        own.back("new_document", "It is there.", {"path": str(path), "folder_name": "Work"})

    return works


def listed(own: Stand) -> str:
    return thread.text_of(own.row_home / "read" / "changes.txt").strip()


def test_what_was_dropped_with_no_line_goes_back_once_and_the_checker_never_hears_of_it(held: Stand) -> None:
    """FALSIFIER: leave it to the Checker, and a round of its own is paid for."""
    held.does["worker"] = hands(held)
    held.does["worker back"] = hands(held, "Left out\nbody 2: there is no kiln on this matter")
    assert held.go() == "filed" and held.steps() == ["lead", "worker", "worker back", "checker"]
    assert DROPPED in held.given("worker back") and DROPPED not in listed(held)


def test_still_owed_after_that_it_is_listed_for_the_checker_and_the_work_is_saved_and_replied_to(held: Stand) -> None:
    """It is never a save's to refuse. FALSIFIER: add it outside the look, and the request ends with SMD."""
    held.does["worker"] = held.does["worker back"] = hands(held)
    assert held.go() == "filed" and held.steps() == ["lead", "worker", "worker back", "checker"]
    assert listed(held).count(DROPPED) == 1 and held.replies() == ["It is there."]
    assert held.sent().count("send_file") == 1


@pytest.mark.parametrize(
    ("note", "items"),
    [("Left out\nbody 2: no kiln", None), ("", ITEMS), ("", ["Dear Rowan,", "The kiln is cold."])],
    ids=["accounted for", "nothing dropped", "made from nothing laid"],
)
def test_work_that_owes_nothing_goes_straight_to_the_checker(held: Stand, note: str, items: list[str] | None) -> None:
    held.does["worker"] = hands(held, note, items)
    assert held.go() == "filed" and held.steps() == ["lead", "worker", "checker"] and listed(held) == ""


@pytest.mark.parametrize("absurd", [True, False], ids=["a number past reading", "no right to read it"])
def test_a_note_that_cannot_be_read_stops_no_save_and_hides_nothing_else_found_wrong(held: Stand, absurd: bool) -> None:
    """FALSIFIER: read the note outside the try. The request ends with SMD, and the empty reply goes unseen."""

    def works(message: str) -> Callable[[], None]:
        def step() -> None:
            note = held.rec.work / "sources.md"
            note.unlink(missing_ok=True)
            hands(held, f"body {'9' * 5000}: no")()
            note.chmod(0o600 if absurd else 0)
            path = str(held.rec.work / "Questions.docx")
            held.back("new_document", message, {"path": path, "folder_name": "Work"})

        return step

    held.does["worker"], held.does["worker back"] = works(""), works("It is there.")
    assert held.go() == "filed" and held.steps() == ["lead", "worker", "worker back", "checker"]
    assert "the reply is empty" in held.given("worker back") and held.replies() == ["It is there."]


def test_what_the_checker_has_judged_is_not_put_to_it_again_after_a_fix(held: Stand) -> None:
    held.does["worker"] = held.does["worker back"] = held.does["fix"] = hands(held)
    held.does["checker"] = lambda: "WRONG: a slip.\nVERDICT: WRONG"
    held.does["confirm"] = lambda: "VERDICT: RIGHT"
    assert held.go() == "filed" and held.steps()[-2:] == ["fix", "confirm"]
    assert DROPPED not in listed(held)


def test_the_worker_can_see_the_same_list_itself(held: Stand) -> None:
    said: list[str] = []
    hands(held)()
    asked = [str(held.rec.work / "Questions.docx")]
    assert tool.run("left", held.seat, held.row_home, asked, said.append) and DROPPED in said[0]
    hands(held, "body 2: no kiln")()
    assert tool.run("left", held.seat, held.row_home, asked, said.append) and DROPPED not in said[1]
