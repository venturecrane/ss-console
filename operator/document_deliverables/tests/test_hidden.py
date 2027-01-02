"""A detail hidden in a PDF with the tool's one verb, in whole requests on the invented workspace: the Checker is given
each place and its close-up, and what is saved does not hold it. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pymupdf = pytest.importorskip("pymupdf")  # the workspace's PDF library: CI's tasks environment has it

from document_deliverables.matter_file.papers import hidden  # noqa: E402 - below the skip, which needs the PDF library asked for first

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


# -- what was hidden in a paper stays hidden ------------------------------------------------------------------------

OTHER = "4417 1234 5678 9113"


def paper(above: int = 0, number: bool = True, pages: int = 1, other: int = 0, at: float = 1.0) -> bytes:
    """Full pages of invented lines, the number under the last of each; ``above`` lines put in over them; another paper
    where ``other``; each page drawn at a share of its size ``at``."""
    lines = [
        f"{'abcdefghijkl'[(n * 5 + other) % 12] * 3}{n * 31 + other * 977} is an invented line {n}" for n in range(26)
    ]
    with pymupdf.open() as doc, pymupdf.open() as small:
        for n in range(pages):
            page = doc.new_page(width=612, height=792)
            said = [f"A new line {k}" for k in range(above)] + [f"{line} of page {n}" for line in lines]
            for k, line in enumerate([*said, f"Number: {SECRET}"] if number else said):
                page.insert_text((72, 80 + 20 * k), line, fontsize=11)
        for n in range(pages if at != 1 else 0):
            sheet = small.new_page(width=612, height=792)
            sheet.show_pdf_page(pymupdf.Rect(20, 20, 20 + 612 * at, 20 + 792 * at), doc, n)
        return bytes((doc if at == 1 else small).tobytes())


def scanned(data: bytes) -> bytes:
    with pymupdf.open("pdf", data) as doc, pymupdf.open() as new:
        for page in doc:
            sheet = new.new_page(width=612, height=792)
            sheet.insert_image(sheet.rect, pixmap=page.get_pixmap(dpi=150))
        return bytes(new.tobytes(deflate=True))


def place(data: bytes, text: str = SECRET) -> list[float]:
    with pymupdf.open("pdf", data) as doc:
        r = doc[0].search_for(text)[0]
        return [r.x0 / 612, r.y0 / 792, r.x1 / 612, r.y1 / 792]


def run(own: Stand, name: str, data: bytes, pages: dict[str, Any]) -> tuple[bool, str]:
    (work := own.rec.work).mkdir(parents=True, exist_ok=True)
    (work / name).write_bytes(data)
    (work / "p.json").write_text(json.dumps({"pages": pages}))
    said = list[str]()
    return tool.run("redact", own.seat, own.row_home, [f"{work}/{name}", f"{work}/p.json"], said.append), " ".join(said)


def dark(data: bytes, page: int, box: list[float]) -> bool:
    """Whether the middle of ``box`` is all bar."""
    with pymupdf.open("pdf", data) as doc:
        x0, y0, x1, y1 = (v * s for v, s in zip(box, (612, 792, 612, 792), strict=True))
        mid = pymupdf.Rect(x0 + 2, (y0 * 2 + y1) / 3, x1 - 2, (y0 + y1 * 2) / 3)
        return max(doc[page - 1].get_pixmap(clip=mid, dpi=100, colorspace=pymupdf.csGRAY).samples) < 30


def told(own: Stand, path: Path) -> str:
    return "\n".join(hidden.listed(own.row_home, path, None))


@pytest.mark.parametrize("scan", [False, True])
def test_a_later_run_that_names_another_page_keeps_what_was_hidden(own: Stand, scan: bool) -> None:
    """FALSIFIER: start the second run from nothing, and page 1's number is in what the client gets."""
    data = paper(pages=3)
    box, data = place(data), scanned(data) if scan else data

    def make(work: Path) -> Path:
        for n in "13":
            assert run(own, "Set.pdf", data, {n: [{"box": box, "why": WHY}]})[0]
        return own.row_home / "hidden" / "Set.pdf"

    own.does["worker"] = hands(own, make)
    seen = list[str]()
    own.does["checker"] = lambda: seen.append(listed(own))
    assert own.go() == "filed"
    assert [dark(saved(own), n, box) for n in (1, 2, 3)] == [True, False, True]
    assert "page 1:" in seen[0] and "page 3:" in seen[0]


def test_runs_on_the_hidden_copy_and_on_the_paper_by_turns_lose_nothing(own: Stand) -> None:
    data, out = paper(pages=3), own.row_home / "hidden" / "Set.pdf"
    box = place(data)
    assert run(own, "Set.pdf", data, {"1": [{"box": box, "why": WHY}]})[0]
    assert run(own, "moved.pdf", out.read_bytes(), {"2": [{"box": box, "why": WHY}]})[0]
    assert run(own, "Set.pdf", data, {"3": [{"box": box, "why": WHY}], "1": [{"find": SECRET, "why": WHY}]})[0]
    assert all(dark(out.read_bytes(), n, box) for n in (1, 2, 3))
    assert told(own, out).count("HIDDEN in") == 3 and why_not(own, out) == ""  # listed twice, hidden once


def test_a_second_place_on_one_page_keeps_the_first(own: Stand) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 100), SECRET)
        page.insert_text((72, 300), OTHER)
        data = bytes(doc.tobytes())
    for words in (SECRET, OTHER):
        assert run(own, "a.pdf", data, {"1": [{"find": words, "why": WHY}]})[0]
    new = (own.row_home / "hidden" / "a.pdf").read_bytes()
    assert dark(new, 1, place(data)) and dark(new, 1, place(data, OTHER))


def test_nothing_to_hide_never_replaces_a_hidden_copy_and_the_whole_paper_has_a_way(own: Stand) -> None:
    data, out = paper(), own.row_home / "hidden" / "a.pdf"
    assert run(own, "a.pdf", data, {"1": [{"find": SECRET, "why": WHY}]})[0]
    was = out.read_bytes()
    ok, said = run(own, "a.pdf", data, {"1": []})
    assert not ok and "under a name of its own" in said and out.read_bytes() == was and why_not(own, out) == ""
    ok, said = run(own, "whole.pdf", data, {"1": []})
    whole = own.row_home / "hidden" / "whole.pdf"
    assert ok and why_not(own, whole) == "" and out.read_bytes() == was
    assert "NOTHING HIDDEN in" in told(own, whole) and "HIDDEN ELSEWHERE" in told(own, whole)


def test_a_place_is_taken_back_only_with_a_reason_and_both_are_told(own: Stand) -> None:
    data, out = paper(), own.row_home / "hidden" / "a.pdf"
    wrong = [0.1, 0.1, 0.3, 0.12]
    assert run(own, "a.pdf", data, {"1": [{"box": wrong, "why": WHY}, {"find": SECRET, "why": WHY}]})[0]
    assert not run(own, "a.pdf", data, {"1": [{"uncover": 1}]})[0]
    assert not run(own, "a.pdf", data, {"1": [{"uncover": 3, "why": "x"}]})[0]
    assert not run(own, "b.pdf", out.read_bytes(), {"1": [{"uncover": 1, "why": "x"}]})[0]
    ok, said = run(own, "a.pdf", data, {"1": [{"uncover": 1, "why": "it was the wrong line"}]})
    assert ok and "is uncovered: it was the wrong line" in said and dark(out.read_bytes(), 1, place(data))
    assert "UNCOVERED in" in told(own, out) and not dark(out.read_bytes(), 1, wrong)
    assert run(own, "a.pdf", data, {"1": [{"box": [0.1, 0.9, 0.2, 0.92], "why": WHY}]})[0]
    assert "UNCOVERED in" in told(own, out)  # said until it is hidden again
    assert run(own, "a.pdf", data, {"1": [{"box": wrong, "why": WHY}]})[0] and "UNCOVERED in" not in told(own, out)


def test_a_paper_that_changed_keeps_its_places_where_it_did_not_and_says_which_it_lost(own: Stand) -> None:
    out, find = own.row_home / "hidden" / "a.pdf", [{"find": SECRET, "why": WHY}]
    with pymupdf.open("pdf", paper(pages=2)) as doc:
        assert run(own, "a.pdf", bytes(doc.tobytes()), {"1": find, "2": find})[0]
        doc[0].insert_text((72, 740), "A line at the foot, which moves nothing.")
        with pymupdf.open("pdf", paper(above=1, pages=2)) as moved:
            doc.delete_page(1)
            doc.insert_pdf(moved, from_page=1, to_page=1)
        changed = bytes(doc.tobytes())
    ok, said = run(own, "a.pdf", changed, {"1": [{"box": [0.1, 0.96, 0.2, 0.98], "why": WHY}]})
    assert ok and dark(out.read_bytes(), 1, place(changed))
    assert "Page 2: a place hidden before" in said and "NO LONGER HIDDEN in" in told(own, out)
    ok, said = run(own, "a.pdf", changed, {"2": find})
    assert ok and "NOT hidden now" not in said and "NO LONGER HIDDEN" not in told(own, out)


def test_the_same_paper_under_another_name_with_less_hidden_in_it_is_told(own: Stand) -> None:
    data = paper(pages=3)
    find = [{"find": SECRET, "why": WHY}]
    assert run(own, "a.pdf", data, {"1": find})[0]
    ok, said = run(own, "b.pdf", data, {"3": find})
    assert (
        ok and "places are hidden on in" in said and "HIDDEN ELSEWHERE" in told(own, own.row_home / "hidden" / "b.pdf")
    )


# -- an unhidden paper is known however it was made again -------------------------------------------------------------


def turned(data: bytes, by: Callable[[Any], object]) -> bytes:
    with pymupdf.open("pdf", data) as doc:
        by(doc[0])
        return bytes(doc.tobytes())


AGAIN: dict[str, Callable[[], bytes]] = {
    **{f"{n} lines above": lambda n=n: paper(above=n) for n in (1, 2, 5)},
    **{f"drawn at {at}": lambda at=at: paper(at=at) for at in (0.98, 0.9, 0.7)},
    "turned": lambda: turned(paper(), lambda page: page.set_rotation(90)),
    "cropped": lambda: turned(paper(), lambda page: page.set_cropbox(pymupdf.Rect(20, 20, 592, 772))),
    "a byte before its header": lambda: b"\n" + paper(),
    "the number on the next page": lambda: over_the_edge(),
    "scanned": lambda: scanned(paper()),
}


def over_the_edge() -> bytes:
    with pymupdf.open("pdf", paper(number=False)) as doc:
        doc.new_page(width=612, height=792).insert_text((72, 80), f"Number: {SECRET}", fontsize=11)
        return bytes(doc.tobytes())


@pytest.mark.parametrize("how", AGAIN)
def test_the_unhidden_paper_made_again_any_way_is_not_saved(own: Stand, how: str) -> None:
    """FALSIFIER: know it by how it looks alone, and one line put in above files the number."""
    assert run(own, "a.pdf", paper(), {"1": [{"find": SECRET, "why": WHY}]})[0]
    at = own.rec.work / "Final set.pdf"
    at.write_bytes(AGAIN[how]())
    assert "are not" in why_not(own, at)


def test_a_scan_of_it_made_smaller_is_not_known_and_the_checker_is_sent_to_look(own: Stand) -> None:
    """What code cannot tell, it says it cannot."""
    assert run(own, "a.pdf", paper(), {"1": [{"find": SECRET, "why": WHY}]})[0]
    at = own.rec.work / "Final set.pdf"
    at.write_bytes(scanned(paper(at=0.8)))
    assert why_not(own, at) == "" and "NOTHING HIDDEN in" in told(own, at)


def over(data: bytes) -> bytes:
    """A bar drawn over the number, which is still under it."""
    with pymupdf.open("pdf", data) as doc:
        doc[0].draw_rect(doc[0].search_for(SECRET)[0], fill=(0, 0, 0), color=(0, 0, 0))
        return bytes(doc.tobytes())


@pytest.mark.parametrize("name", ["Final set.pdf", "a.pdf"])
def test_a_hidden_copy_saved_again_by_something_else_is_refused_for_what_is_so(own: Stand, name: str) -> None:
    """FALSIFIER: one refusal for both, and it says of a file whose places are dark that they are not hidden."""
    assert run(own, "a.pdf", paper(pages=2), {"1": [{"find": SECRET, "why": WHY}]})[0]
    at, out = own.rec.work / name, own.row_home / "hidden" / "a.pdf"
    with pymupdf.open(out) as doc:
        again = bytes(doc.tobytes(garbage=4, clean=True))
    assert again != out.read_bytes()
    for same in (again, scanned(out.read_bytes())):
        at.write_bytes(same)
        said = why_not(own, at)
        assert "can no longer be confirmed" in said and str(out) in said and "are not" not in said
    for shows in (paper(pages=2), over(paper(pages=2)), scanned(paper(pages=2))):
        at.write_bytes(shows)
        assert "in this file they are not" in why_not(own, at)


def test_a_line_put_in_by_a_fix_does_not_file_the_number(own: Stand) -> None:
    def make(_work: Path) -> Path:
        assert run(own, "a.pdf", paper(), {"1": [{"find": SECRET, "why": WHY}]})[0]
        return own.row_home / "hidden" / "a.pdf"

    own.does["worker"] = hands(own, make)
    own.does["checker"] = lambda: "A line is missing.\nVERDICT: WRONG"
    own.does["fix"] = hands(own, written(paper(above=1)))
    own.go()
    assert not own.seat.matters[MATTER]["files"]


def test_what_was_hidden_is_kept_as_hashes_that_differ_by_request(own: Stand, tmp_path: Path) -> None:
    find = {"1": [{"find": SECRET, "why": WHY}]}
    assert run(own, "a.pdf", paper(), find)[0]
    (tmp_path / "a.pdf").write_bytes(paper())
    (tmp_path / "p.json").write_text(json.dumps({"pages": find}))
    assert hidden.redact(tmp_path, tmp_path / "a.pdf", tmp_path / "p.json", print)
    kept = list[Any]()
    for home in (own.row_home, tmp_path):
        (at,) = (home / "hidden").glob("*.json")
        text = at.read_text()
        assert not any(w in text for w in (SECRET, SECRET.replace("-", ""), "invented line"))
        kept.append(json.loads(text)["pages"]["1"]["places"][0]["words"])
    assert kept[0] and kept[0] != kept[1]


@pytest.mark.parametrize("other", [paper(number=False, other=3), b"%PDF-1.7\nnope"], ids=["text", "broken"])
def test_another_paper_is_saved_and_one_that_does_not_open_is_named_to_the_checker(own: Stand, other: bytes) -> None:
    assert run(own, "a.pdf", paper(), {"1": [{"find": SECRET, "why": WHY}]})[0]
    at = own.rec.work / "Other.pdf"
    at.write_bytes(other)
    assert why_not(own, at) == "" and ("does not open" in told(own, at)) == (b"nope" in other)


def locked() -> bytes:
    with pymupdf.open("pdf", paper(number=False, other=3)) as doc:
        return bytes(doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b"))


@pytest.mark.parametrize("beside", [locked, lambda: paper(number=False, other=3)], ids=["locked", "moved"])
def test_a_locked_paper_or_a_moved_hidden_copy_does_not_stop_the_request(
    own: Stand, beside: Callable[[], bytes]
) -> None:
    """FALSIFIER: open each with no guard, or the hidden copy only where it was made, and it ends at SMD."""

    def works() -> None:
        assert run(own, "a.pdf", paper(), {"1": [{"find": SECRET, "why": WHY}]})[0]
        mine, second = own.rec.work / "Exhibits, redacted.pdf", own.rec.work / "Second.pdf"
        (own.row_home / "hidden" / "a.pdf").rename(mine)
        second.write_bytes(beside())
        both = [{"path": str(p), "name": p.name, "folder_name": "Work"} for p in (mine, second)]
        own.back("new_document", "They are there.", *both)

    seen = list[str]()
    own.does["worker"], own.does["checker"] = works, lambda: seen.append(listed(own))
    assert own.go() == "filed" and len(own.seat.matters[MATTER]["files"]) == 2
    assert "NOTHING HIDDEN in" in seen[0]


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
