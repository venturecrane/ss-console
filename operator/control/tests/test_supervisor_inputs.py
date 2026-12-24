"""What the Supervisor is given, from an invented row's home: each paper, what is left out and that it is said."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from control import checklist_run as cr
from control import supervisor_inputs as si
from control.supervisor_word import word
from control.tests.parts import World, prop
from control.tests.test_supervisor import NS, Desk, docx, eyes
from workrunner_adapters import page_heads
from workrunner_adapters.verify_pictures import LEAD_MARK

STYLES = f"""<w:styles {NS}>
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Quill"/><w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="N"><w:name w:val="Plain"/></w:style>
<w:style w:type="paragraph" w:styleId="H"><w:name w:val="Head"/><w:basedOn w:val="N"/>
 <w:pPr><w:jc w:val="center"/><w:spacing w:after="240" w:line="480"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="H2"><w:name w:val="Head Two"/><w:basedOn w:val="H"/><w:rPr><w:b w:val="0"/><w:i/></w:rPr></w:style>
</w:styles>"""


def para(text: str, style: str = "", run: str = "", more: str = "") -> str:
    kept = f"<w:pPr>{f'<w:pStyle w:val={chr(34)}{style}{chr(34)}/>' if style else ''}{more}</w:pPr>"
    return f"<w:p>{kept}<w:r><w:rPr>{run}</w:rPr><w:t>{text}</w:t></w:r></w:p>"


def look(raw: str, **parts: str) -> dict[str, str]:
    got = word(docx(raw=raw, styles=STYLES, **parts))
    assert got is not None
    return dict(got.look())


@pytest.mark.parametrize(
    ("raw", "says", "not_says"),
    [
        (para("Plain"), ("Quill 10 pt", "left"), ("bold",)),
        (para("Head", "H"), ("Quill 14 pt bold", "center", "after 12 pt", "line 2"), ()),
        (para("Two", "H2"), ("Quill 14 pt italic", "center"), ("bold",)),
        (para("Own", "H", '<w:rFonts w:ascii="Reed"/><w:sz w:val="23"/>'), ("Reed 11.5 pt bold",), ("Quill",)),
        (para("Set in", more='<w:ind w:left="720" w:hanging="360"/>'), ("left 0.50in", "hanging 0.25in"), ()),
    ],
)
def test_the_look_is_what_prints_through_styles_and_defaults(raw: str, says: tuple, not_says: tuple) -> None:
    got = look(raw)["P1"]
    assert all(s in got for s in says) and not any(s in got for s in not_says)


def test_the_page_the_numbering_and_the_footer_are_said() -> None:
    page = '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:left="2160" w:right="720"/><w:lnNumType w:countBy="1"/></w:sectPr>'  # fmt: skip
    listed = para("First", more='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="4"/></w:numPr>')
    numbering = f'<w:numbering {NS}><w:abstractNum w:abstractNumId="9"><w:lvl w:ilvl="0"><w:numFmt w:val="upperRoman"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum><w:num w:numId="4"><w:abstractNumId w:val="9"/></w:num></w:numbering>'  # fmt: skip
    footer = f"<w:ftr {NS}><w:p><w:r><w:instrText>PAGE</w:instrText></w:r></w:p></w:ftr>"
    got = look(listed + page, numbering=numbering, footer1=footer)
    assert all(s in got["page setup 1"] for s in ("8.50in x 11.00in", "left margin 1.50in", "line numbers every 1"))
    assert 'numbered "%1." upperRoman level 1' in got["P1"] and "field PAGE" in got["footer1 P1"]


def test_deleted_words_and_the_files_own_notes_are_hidden_not_words() -> None:
    gone = "<w:p><w:del><w:r><w:delText>the old name</w:delText></w:r></w:del><w:r><w:t>the new</w:t></w:r></w:p>"
    got = word(docx(raw=gone, comments=f"<w:comments {NS}>ask Pat</w:comments>"))
    assert got is not None and got.words() == [("P1", "the new")]
    hidden = dict(got.hidden())
    assert hidden["P1 deleted"] == "the old name" and "ask Pat" in hidden["word/comments.xml"]


@pytest.mark.parametrize("text", ["[P9] not a place", "one\n[P2] two", "[", "plain"])
def test_words_that_look_like_a_place_are_read_back_as_words(tmp_path: Path, text: str) -> None:
    si.write_paper(tmp_path / "a.txt", [("P1", text), ("P2", "end")])
    got = si.read_paper(tmp_path / "a.txt")
    assert set(got) == {"P1", "P2"} and got["P1"].split() == text.split()


# -- the folder --


def lay(desk: Desk, told: si.Told | None = None, **over: Any) -> si.Folder:
    folder = si.lay(desk.ctx, desk.home / "laid", eyes(**over), told or si.Told())
    folder.done()
    return folder


def text(folder: si.Folder, name: str) -> str:
    return (folder.root / name).read_text(encoding="utf-8")


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def index(desk: Desk, **over: Any) -> None:
    path = desk.home / "prepared" / "index.json"
    got = json.loads(path.read_text(encoding="utf-8"))
    got["files"].append(
        {"name": "Letter.pdf", "file_id": "f3", "kind": "pdf", "text": "text/letter.txt", "no_text": [], **over}
    )
    path.write_text(json.dumps(got), encoding="utf-8")
    (desk.home / "prepared" / "text" / "letter.txt").write_text(
        "=== Letter.pdf | page 1 ===\nPRIVATE", encoding="utf-8"
    )


def test_what_is_held_out_of_the_matter_is_named_and_never_laid(desk: Desk) -> None:
    index(desk, walled=True, no_text=[2])
    saved = desk.home / "pages" / "f3"
    saved.mkdir(parents=True)
    (saved / "1.txt").write_text("=== Letter.pdf | page 1 ===\nPRIVATE", encoding="utf-8")
    copies = desk.home / "case-files" / "files"
    copies.mkdir(parents=True)
    (copies / "f3 Letter.pdf").write_bytes(b"PRIVATE")
    result = json.loads((desk.home / "result.json").read_text(encoding="utf-8"))
    result["claims"] = [{"file": "Letter.pdf", "page": 1}]
    (desk.home / "result.json").write_text(json.dumps(result), encoding="utf-8")
    folder = lay(desk)
    every = [p for p in folder.root.rglob("*") if p.is_file()]
    assert not any(b"PRIVATE" in p.read_bytes() for p in every)
    assert not any("Letter" in p.name for p in every)
    assert "held out" in text(folder, "index.txt")


def test_the_same_file_not_held_out_is_laid(desk: Desk) -> None:
    index(desk)
    folder = lay(desk)
    assert "PRIVATE" in text(folder, "matter/Letter.pdf.txt")
    assert folder.papers["matter/Letter.pdf.txt"]["group"] == si.MATTER


def test_a_saved_email_says_who_wrote_it_and_when(desk: Desk) -> None:
    folder = lay(desk)
    got = folder.read("emails/Paint.eml.txt")
    assert (got["sender"].strip(), got["date"].strip()) == ("pat@example.com", "2 May")
    assert "from pat@example.com, 2 May" in text(folder, "index.txt")


def test_a_new_version_comes_with_the_copy_it_replaces_and_the_change(desk: Desk) -> None:
    result = json.loads((desk.home / "result.json").read_text(encoding="utf-8"))
    result["files"][0]["revises"] = "f7"
    (desk.home / "result.json").write_text(json.dumps(result), encoding="utf-8")
    assert "live copy it replaces is not here" in text(lay(desk), "index.txt")
    copies = desk.home / "case-files" / "files"
    copies.mkdir(parents=True)
    (copies / "f7 Boat.docx").write_bytes(docx("The boat is grey.", "Two oars came with it.", "We ask for three oars."))
    folder = lay(desk)
    changed = text(folder, "base/changes.txt")
    assert "The boat is grey." in changed and "The boat is green." in changed and "Two oars" not in changed
    assert folder.papers["base/Boat.docx.txt"]["group"] == si.BASE


@pytest.mark.parametrize(
    ("folder", "said"),
    [
        ({"path": "Letters/Sent"}, "new, in folder: Letters/Sent"),
        ({"id": "d1"}, "new, in folder: d1"),
        ({"same_as": "f7"}, "new, beside file f7"),
        (None, "new, in folder: (not named)"),
    ],
)
def test_where_a_new_file_goes_is_what_the_result_says(desk: Desk, folder: Any, said: str) -> None:
    result = json.loads((desk.home / "result.json").read_text(encoding="utf-8"))
    result["files"][0]["folder"] = folder
    (desk.home / "result.json").write_text(json.dumps(result), encoding="utf-8")
    assert said in text(lay(desk), "folders.txt")


def test_the_thread_is_told_in_order_with_what_came_after(desk: Desk) -> None:
    request = desk.home / "inputs" / "request"
    request.mkdir(parents=True)
    (request / "thread.txt").write_text("From: a\n\nfirst\n\n---\n\nFrom: b\n\nsecond", encoding="utf-8")
    (request / "request.txt").write_text("From: b\n\nsecond\n", encoding="utf-8")
    later = {"messages": [{"sender": "a", "received_at": "2", "text": "fourth"}, {"sender": "a", "received_at": "1", "text": "third"}]}  # fmt: skip
    (desk.home / "thread").mkdir()
    (desk.home / "thread" / "after-claim.json").write_text(json.dumps(later), encoding="utf-8")
    got = lay(desk).read("thread.txt")
    assert [v.split()[-1] for v in got.values()] == ["first", "second", "third", "fourth"]


def shelf(desk: Desk, sub: str, name: str, words: str) -> Path:
    path = desk.home / "library" / "letters" / sub / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(docx(words))
    return path


def test_the_starting_paper_is_named_and_the_same_file_laid_once(desk: Desk) -> None:
    start = shelf(desk, "examples", "Old letter.docx", "Dear Pat")
    shelf(desk, "examples", "Copy of old letter.docx", "Dear Pat")
    shelf(desk, "others", "Someone else.docx", "Hi")
    folder = lay(desk, si.Told(starting=start))
    laid = [p["name"] for r, p in folder.papers.items() if p["group"] == si.EXAMPLE and r.endswith(".docx.txt")]
    assert laid == ["Old letter.docx"]
    assert "THE PAPER THE WORK STARTED FROM: Old letter.docx" in text(folder, "index.txt")


def test_a_page_that_could_not_be_drawn_or_is_past_the_most_is_said(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    index(desk, no_text=[4, 5, 6])
    copies = desk.home / "case-files" / "files"
    copies.mkdir(parents=True)
    (copies / "f3 Letter.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(si, "MATTER_DRAWN", 2)

    def draw(_: Path, pages: Sequence[int] | None) -> dict[int, bytes]:
        return {n: b"png" for n in pages or () if n != 5}

    folder = lay(desk, draw=draw)
    said = text(folder, "index.txt")
    assert (folder.root / "matter" / "Letter.pdf page 4.png").is_file()
    assert "no picture could be made of: 5" in said and "page 6 was not drawn" in said
    assert "finished/a.docx | no picture could be made of: every page" in said


def test_only_this_persons_last_work_on_this_matter_is_shown(desk: Desk) -> None:
    for name, who, on, sent in (("r2", "pat", "m1", True), ("r3", "lee", "m1", True), ("r4", "pat", "m2", True), ("r5", "pat", "m1", False)):  # fmt: skip
        home = desk.home.parent / name
        home.mkdir()
        (home / "requester").write_text(who, encoding="utf-8")
        (home / "matter").write_text(on, encoding="utf-8")
        (home / "result.json").write_text(json.dumps({"message": f"reply of {name}", "files": []}), encoding="utf-8")
        if sent:
            (home / "delivered.json").write_text("{}", encoding="utf-8")
    (desk.home / "requester").write_text("pat", encoding="utf-8")
    folder = lay(desk)
    assert [r for r in folder.papers if r.startswith("delivered/")] == ["delivered/r2.txt"]


def test_only_the_lines_the_checklist_left_open_are_given(tmp_path: Path) -> None:
    lines = {"one": "Say vessel.", "two": "Sign in blue.", "three": "Count the oars."}
    desk = Desk(tmp_path, lines=lambda ctx: lines)
    desk.done.does_not_apply.append(("a_row", "one"))
    desk.done.not_verified.append(cr.NotVerified("a_row", "two", "It is so", "nothing_to_read"))
    desk.ask()
    given = desk.given("profile.txt")
    assert "Say vessel." in given and "Sign in blue." in given and "Count the oars." not in given


def test_what_a_row_could_not_settle_is_said_with_its_file_and_once(desk: Desk) -> None:
    desk.done.outcomes.append(cr.Outcome("hull_dry", "a.docx", cr.NOT_VERIFIED, "code"))
    for _ in range(2):
        desk.done.not_verified.append(cr.NotVerified("hull_dry", "x", "The hull is dry", "c", "Not seen.", "a.docx"))
    desk.ask()
    assert desk.given("properties.txt").count("(a.docx: Not seen.)") == 1
    assert "not verified: The hull is dry (a.docx: Not seen.)" in desk.given("properties.txt")


def test_work_that_changed_since_it_was_read_is_not_laid(tmp_path: Path) -> None:
    world = World(tmp_path / "row", prop("ink_not_grey", "grey_ink"))
    ctx = cr.load_work(world.home, world.ports, {})
    (world.home / "a.docx").write_text("other", encoding="utf-8")
    assert ctx.files[0].sha256 != hashlib.sha256(b"other").hexdigest()
    with pytest.raises(cr.Fault):
        si.lay(ctx, tmp_path / "laid", eyes(), si.Told())


def test_a_file_that_is_no_word_file_is_read_by_page(desk: Desk) -> None:
    desk.write(b"%PDF")
    folder = lay(desk, pages=lambda path: ["one", "", "three", "four", " "], hidden=lambda path: {"author": "Pat"})
    assert list(folder.read("finished/a.docx.txt")) == ["page 1", "page 2", "page 3", "page 4", "page 5"]
    assert "Pat" in text(folder, "finished/a.docx.hidden.txt")
    assert sorted(p.name for p in (folder.root / "finished").glob("*.png")) == [
        f"a.docx page {n}.png" for n in (1, 2, 3, 5)
    ]


def test_a_page_the_lead_read_itself_is_laid_and_said_to_be(desk: Desk) -> None:
    """Through the program that saves it (row_tools save), so the head it writes is the head read here."""
    saved = desk.home / "pages" / "f3"
    saved.mkdir(parents=True)
    marked = page_heads.head("Letter.pdf", 2, LEAD_MARK)
    (saved / "2.txt").write_text(f"{marked}\nThe second page.", encoding="utf-8")
    (saved / "3.txt").write_text("a page saved with no head", encoding="utf-8")
    index(desk)
    got = text(lay(desk), "matter/Letter.pdf.txt")
    assert "[page 1] PRIVATE" in got and f"[page 2, {LEAD_MARK}] The second page." in got and "no head" not in got


def test_text_with_no_page_head_has_no_pages() -> None:
    assert page_heads.pages("") == page_heads.pages("words\n=== not a head ===\nmore") == []
