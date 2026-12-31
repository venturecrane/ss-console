"""A detail hidden in a PDF with the tool's one verb, in whole requests on the invented workspace: the Checker is given
each place and its close-up, and what is saved does not hold it. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf")  # the workspace's PDF library: CI's jobs environment has it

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
