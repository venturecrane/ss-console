"""A detail hidden in a PDF with the tool's one verb, in whole requests on the invented workspace: the Checker is given
each place and its close-up, and what is saved does not hold it. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf")  # the workspace's PDF library: CI's jobs environment has it

from tasks.matter import hidden  # noqa: E402 - below the skip, which needs the PDF library asked for first

from document_deliverables import tool  # noqa: E402 - below the skip, which needs the PDF library asked for first
from document_deliverables.tests.plumbing.fake_seat import MATTER  # noqa: E402 - below the skip, which needs the PDF library asked for first
from document_deliverables.tests.stand import Stand  # noqa: E402 - below the skip, which needs the PDF library asked for first
from document_deliverables.tests.stand import stand as own  # noqa: E402 - below the skip, which needs the PDF library asked for first

__all__ = ["own"]  # the fixture
SECRET, WHY = "900-12-3456", "the court's rule on personal numbers"


def letter(pages: int = 2) -> Any:
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=612, height=792)
        for line in range(6):
            page.insert_text((72, 200 + 20 * line), f"Page {n + 1}, line {line + 1} of an invented letter.")
    doc[-1].insert_text((102, 154), SECRET, fontsize=14)
    return doc


def hands(own: Stand, make: Callable[[Path], Path]) -> Callable[[], None]:
    def works() -> None:
        own.rec.work.mkdir(parents=True, exist_ok=True)
        path = make(own.rec.work)
        own.back("new_document", "It is there.", {"path": str(path), "name": "Exhibits.pdf", "folder_name": "Work"})

    return works


def written(data: bytes) -> Callable[[Path], Path]:
    def make(work: Path) -> Path:
        (work / "Exhibits.pdf").write_bytes(data)
        return work / "Exhibits.pdf"

    return make


def redacted(own: Stand, pages: dict[str, Any]) -> Callable[[Path], Path]:
    """The Worker runs the verb on what lies in its folder."""

    def make(work: Path) -> Path:
        if not (work / "Exhibits.pdf").exists():
            (work / "Exhibits.pdf").write_bytes(letter().tobytes())
        (work / "places.json").write_text(json.dumps({"pages": pages}))
        said = list[str]()
        assert tool.run(
            "redact", own.seat, own.row_home, [f"{work}/Exhibits.pdf", f"{work}/places.json"], said.append
        ), said
        return own.row_home / "hidden" / "Exhibits.pdf"

    return make


def saved(own: Stand) -> bytes:
    (one,) = own.seat.matters[MATTER]["files"].values()
    return one["data"]


def holds(data: bytes) -> bool:
    """Whether the number is anywhere in the file: in its words, or in any object, a loose one too."""
    ways = [SECRET.encode(), SECRET.encode().hex().encode()]
    with pymupdf.open("pdf", data) as doc:
        parts = [data, *(p.get_text().encode() for p in doc)]
        parts += [doc.xref_stream(x) or b"" for x in range(1, doc.xref_length()) if doc.xref_is_stream(x)]
    return any(w in part for w in ways for part in parts)


def listed(own: Stand) -> str:
    at = own.row_home / "read" / "changes.txt"
    return at.read_text() if at.is_file() else ""


def test_a_place_hidden_is_shown_to_the_checker_and_saved_once_with_one_reply(own: Stand) -> None:
    own.does["worker"] = hands(own, redacted(own, {"2": [{"find": SECRET, "why": WHY}]}))
    seen = list[str]()
    own.does["checker"] = lambda: seen.append(listed(own))
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"]
    assert own.sent().count("send_file") == 1 and own.replies() == ["It is there."]
    assert not holds(saved(own))
    (line,) = [x for x in seen[0].splitlines() if x.startswith("HIDDEN in ")]
    assert "page 2" in line and WHY in line and SECRET not in line
    printed, held = line.split("As it prints: ")[1].split(" What the file holds: ")
    assert Path(printed).is_file() and Path(held).is_file()


def test_a_place_the_checker_finds_wrong_is_hidden_again_and_shown_again(own: Stand) -> None:
    """FALSIFIER: list the places once, and the second look has no close-up of what was put right."""
    own.does["worker"] = hands(own, redacted(own, {"2": [{"box": [0.1, 0.8, 0.3, 0.82], "why": WHY}]}))
    own.does["checker"] = lambda: "The number on page 2 still shows.\nVERDICT: WRONG"
    own.does["fix"] = hands(own, redacted(own, {"2": [{"find": SECRET, "why": WHY}]}))
    seen = list[str]()
    own.does["confirm"] = lambda: seen.append(listed(own))
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker", "fix", "confirm"]
    assert "HIDDEN in " in seen[0] and own.sent().count("send_file") == 1 and own.replies() == ["It is there."]
    assert not holds(saved(own))


def test_a_paper_nothing_was_hidden_in_is_saved_as_the_same_bytes_and_nothing_is_listed(own: Stand) -> None:
    plain = letter().tobytes()
    own.does["worker"] = hands(own, written(plain))
    assert own.go() == "filed" and saved(own) == plain and "HIDDEN" not in listed(own)


def test_what_cannot_be_hidden_makes_nothing_and_says_why(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    (own.rec.work / "a.pdf").write_bytes(b"no pdf")
    (own.rec.work / "p.json").write_text("{}")
    said = list[str]()
    words = [str(own.rec.work / "a.pdf"), str(own.rec.work / "p.json")]
    assert not tool.run("redact", own.seat, own.row_home, words, said.append)
    assert "Nothing was made" in said[0] and not (own.row_home / "hidden").exists()


# -- the hidden copy is the one that is saved ------------------------------------------------------------------------

PLACES = {"2": [{"find": SECRET, "why": WHY}]}


def rebuilt(work: Path, to: Path) -> Path:
    """The paper made again from the unhidden one, with a line changed."""
    with pymupdf.open(work / "Exhibits.pdf") as doc:
        doc[0].insert_text((72, 700), "One more invented line.")
        to.write_bytes(doc.tobytes())
    return to


LOST: dict[str, Callable[[Stand], Path]] = {
    "the paper it was made from": lambda own: own.rec.work / "Exhibits.pdf",
    "made again where the hidden one lay": lambda own: rebuilt(own.rec.work, own.row_home / "hidden" / "Exhibits.pdf"),
    "changed, and at another path": lambda own: rebuilt(own.rec.work, own.rec.work / "Final set.pdf"),
}


@pytest.mark.parametrize("how", LOST)
def test_a_worker_that_hands_back_the_unhidden_paper_is_sent_back_and_only_the_hidden_one_is_saved(
    own: Stand, how: str
) -> None:
    """FALSIFIER: let any PDF through, and the number is in what the client gets."""

    def make(work: Path) -> Path:
        redacted(own, PLACES)(work)
        return LOST[how](own)

    own.does["worker"] = hands(own, make)
    own.does["worker back"] = hands(own, redacted(own, PLACES))
    assert own.go() == "filed" and not holds(saved(own)) and own.sent().count("send_file") == 1


@pytest.mark.parametrize("how", LOST)
def test_a_fix_that_loses_what_was_hidden_is_not_saved(own: Stand, how: str) -> None:
    own.does["worker"] = hands(own, redacted(own, PLACES))
    own.does["checker"] = lambda: "A word on page 1 is wrong.\nVERDICT: WRONG"
    own.does["fix"] = hands(own, lambda _work: LOST[how](own))
    seen = list[str]()
    own.does["confirm"] = lambda: seen.append(listed(own))
    own.go()
    assert not any(holds(f["data"]) for f in own.seat.matters[MATTER]["files"].values())
    assert all("NOTHING HIDDEN in" in s for s in seen)


def why_not(own: Stand, path: Path, over: str = "") -> str:
    return " ".join(hidden.unhidden(own.row_home, path, path.read_bytes(), over))


def test_both_the_hidden_paper_and_the_whole_one_handed_back_names_the_whole_one(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    good = redacted(own, PLACES)(own.rec.work)
    assert why_not(own, good) == "" and "are not" in why_not(own, own.rec.work / "Exhibits.pdf")


def test_a_hidden_copy_is_never_a_new_version_of_the_clients_own_paper(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    assert "no file_id" in why_not(own, redacted(own, PLACES)(own.rec.work), "an-invented-id")


def test_an_older_hidden_copy_is_not_the_one_to_save(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    first = redacted(own, {"2": [{"box": [0.1, 0.8, 0.3, 0.82], "why": WHY}]})(own.rec.work)
    old = own.rec.work / "old.pdf"
    old.write_bytes(first.read_bytes())
    new = redacted(own, PLACES)(own.rec.work)
    assert why_not(own, new) == "" and "again since" in why_not(own, old)


def test_another_paper_of_the_same_work_is_saved_as_it_is(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    redacted(own, PLACES)(own.rec.work)
    other = own.rec.work / "Declaration.pdf"
    with pymupdf.open() as doc:
        for n in range(30):
            page = doc[0] if n else doc.new_page(width=612, height=792)
            page.insert_text((72, 90 + 20 * n), f"{n * 7919 % 991} is a line of a declaration, invented")
        other.write_bytes(doc.tobytes())
    assert why_not(own, other) == ""


def test_the_way_out_that_is_named_for_a_paper_much_like_it_works(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    redacted(own, PLACES)(own.rec.work)
    twin = rebuilt(own.rec.work, own.rec.work / "Twin.pdf")
    assert "much like" in why_not(own, twin)
    (own.rec.work / "none.json").write_text(json.dumps({"pages": {"1": []}}))
    said = list[str]()
    assert tool.run("redact", own.seat, own.row_home, [str(twin), f"{own.rec.work}/none.json"], said.append), said
    assert why_not(own, own.row_home / "hidden" / "Twin.pdf") == ""


def test_two_papers_of_one_name_each_keep_their_hidden_copy(own: Stand) -> None:
    own.rec.work.mkdir(parents=True, exist_ok=True)
    first = redacted(own, PLACES)(own.rec.work)
    was = first.read_bytes()
    (own.rec.work / "b").mkdir()
    second = own.rec.work / "b" / "Exhibits.pdf"
    second.write_bytes(letter(3).tobytes())
    (own.rec.work / "b.json").write_text(json.dumps({"pages": {"3": PLACES["2"]}}))
    assert tool.run("redact", own.seat, own.row_home, [str(second), f"{own.rec.work}/b.json"], print)
    assert first.read_bytes() == was and why_not(own, own.row_home / "hidden" / "Exhibits (2).pdf") == ""
