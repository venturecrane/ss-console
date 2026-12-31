"""A new version whose body says what the live file says (document_deliverables/support/look_only.py), through result_check
``run``: told to the lead once in a line that names what differs, then passed; refused only when nothing differs. One
invented letter with a header, its logo, a footnote, a comment and a table."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from records_contract import first_copy

from document_deliverables.support import look_only, result_check

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = f'xmlns:w="{W}" xmlns:r="{REL}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
DOC, HEAD, NOTES = "word/document.xml", "word/header1.xml", "word/footnotes.xml"
LOGO = '<w:r><w:drawing><a:blip r:embed="rLogo"/></w:drawing></w:r>'
ASKS = "Confirm that is what was asked, or put it back."


def _p(text: str) -> str:
    return f'<w:p w:rsidR="00A1"><w:pPr/><w:r><w:rPr><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def _rels(*said: tuple[str, str, str]) -> str:
    made = "".join(f'<Relationship Id="{i}" Type="{REL}/{k}" Target="{t}"/>' for i, k, t in said)
    return f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{made}</Relationships>'


TABLE = f"<w:tbl><w:tblPr/><w:tr><w:tc>{_p('Lamps lit').replace('24', '22')}</w:tc></w:tr></w:tbl>"
PARTS = {
    "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="png" ContentType="image/png"/><Default Extension="jpeg" ContentType="image/jpeg"/></Types>',
    "_rels/.rels": _rels(("rId1", "officeDocument", DOC)),
    DOC: f"<w:document {NS}><w:body>{_p('The lantern keeper wrote twice.')}{TABLE}{_p('Signed')}"
    '<w:sectPr><w:headerReference w:type="default" r:id="rHead"/><w:pgMar w:left="1440" w:right="1440"/></w:sectPr>'
    "</w:body></w:document>",
    "word/_rels/document.xml.rels": _rels(("rHead", "header", "header1.xml"), ("rNotes", "footnotes", "footnotes.xml")),
    HEAD: f"<w:hdr {NS}><w:p>{LOGO}</w:p>{_p('Fenwick and Reeve')}</w:hdr>",
    "word/_rels/header1.xml.rels": _rels(("rLogo", "image", "media/logo.png")),
    NOTES: f'<w:footnotes {NS}><w:footnote w:id="2">{_p("Kept at the gate.")}</w:footnote></w:footnotes>',
    "word/comments.xml": f'<w:comments {NS}><w:comment w:id="5">{_p("Check this.")}</w:comment></w:comments>',
    "word/settings.xml": f'<w:settings {NS}><w:rsids><w:rsid w:val="00A1"/></w:rsids></w:settings>',
    "word/styles.xml": f'<w:styles {NS}><w:docDefaults/></w:styles>',
    "docProps/core.xml": "<kept>saved on a day</kept>",
    "word/media/logo.png": "a lantern, drawn",
}  # fmt: skip


def _file(parts: dict[str, str], day: int = 1) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(zipfile.ZipInfo(name, (2031, 3, day, 0, 0, 0)), text)
    return out.getvalue()


LIVE = _file(PARTS)


def _with(*changes: tuple[str, str, str]) -> bytes:
    parts = dict(PARTS)
    for name, was, now in changes:
        assert was in parts[name], (name, was)
        parts[name] = parts[name].replace(was, now)
    return _file(parts)


def _saved_again() -> bytes:
    """The live file as a program that opens and saves it writes it: every part again, in other quotes, with other
    revision ids, the package's lists in another order and without the types it does not need, on another day."""
    parts = {n: t.replace("00A1", "00B2").replace("<w:pPr/>", "<w:pPr></w:pPr>").replace("keeper wrote", "keeper&#32;wrote")
             for n, t in PARTS.items()}  # fmt: skip
    parts = {n: "<?xml version='1.0' encoding='UTF-8'?>\n" + t if t.startswith("<") else t for n, t in parts.items()}
    types = '<Default Extension="jpeg" ContentType="image/jpeg"/>'
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(types, "")
    made = PARTS["word/_rels/document.xml.rels"]
    one, two = made.index("<Relationship "), made.rindex("<Relationship ")
    end = made.index("</Relationships>")
    parts["word/_rels/document.xml.rels"] = made[:one] + made[two:end] + made[one:two] + made[end:]
    parts["docProps/core.xml"] = "<kept>saved on another day</kept>"
    return _file(dict(reversed(parts.items())), day=9)


def _run(tmp_path: Path, new: bytes, was: bytes = LIVE) -> dict[str, Any]:
    home = tmp_path / "workrunner" / "owed-1"
    live = home / "case-files" / "files"
    live.mkdir(parents=True, exist_ok=True)
    (live / "f1 Letter.docx").write_bytes(was)
    first_copy.keep(home, "f1", hashlib.sha256(was).hexdigest())
    made = tmp_path / "new.docx"
    made.write_bytes(new)
    row = {"id": "owed-1", "matter_id": "m-1", "envelope": {"work_kind": "drafting"}}
    result_check.run(home, row, {"form": "revision", "files": [{"path": str(made), "file_id": "f1"}]}, owed="owed-1")
    return json.loads((home / result_check.CHECK_JSON).read_text())


@pytest.mark.parametrize(
    "new", [LIVE, _file(PARTS, day=7), _saved_again()], ids=["the live file", "zipped again", "saved again"]
)
def test_a_version_in_which_nothing_differs_is_refused_every_time(tmp_path: Path, new: bytes) -> None:
    """FALSIFIER: compare the parts byte for byte and a file merely saved again is told as a change of look."""
    for _ in range(3):
        got = _run(tmp_path, new)
        assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["conform_nothing_restyled"]


NARROW = (DOC, 'w:left="1440"', 'w:left="1080"')
ONLY = "Only the look changed."


@pytest.mark.parametrize("matter", ["m-1", "m-2"])
def test_what_a_save_takes_out_of_a_file_is_never_told_as_the_leads_change(tmp_path: Path, matter: str) -> None:
    """The live file says it is this matter's, or another's, whose hidden parts a new version leaves behind."""
    hides = {"docProps/custom.xml": f'<p><property name="MatterId"><v>{matter}</v></property></p>'}
    core = {"docProps/core.xml": "<c><dc:title>Kept</dc:title></c>"}
    settings = {"word/settings.xml": f"<w:settings {NS}><w:docVars><w:docVar/></w:docVars></w:settings>"}
    was = PARTS | hides | core | settings
    for _ in range(3):
        got = _run(tmp_path, _file(was), _file(was))
        assert got["ok"] is False and [f["code"] for f in got["findings"]] == ["conform_nothing_restyled"]
    got = _run(tmp_path, _file(was | {DOC: PARTS[DOC].replace(*NARROW[1:])}), _file(was))
    assert [f.get("say") for f in got["findings"]] == [f"The body's words are the same as the live file. {ONLY} {ASKS}"]


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ([NARROW], ONLY),
        ([(DOC, 'w:val="22"', 'w:val="18"')], ONLY),
        ([("word/styles.xml", "<w:docDefaults/>", "<w:docDefaults><w:rPrDefault/></w:docDefaults>")], ONLY),
        ([NARROW, ("word/media/logo.png", "lantern", "bell")], "These differ from it too: pictures."),
        ([(HEAD, LOGO, "")], "These differ from it too: pictures."),
        ([NARROW, (NOTES, "at the gate", "at the wall")], "These differ from it too: footnote or endnote words."),
        ([(HEAD, "Fenwick and Reeve", "Reeve")], "These differ from it too: header or footer words."),
        ([("word/comments.xml", "Check this.", "Fine.")], "These differ from it too: tracked changes or comments."),
        ([(DOC, _p("Signed"), f'<w:ins w:author="Orla">{_p("Signed")}</w:ins>')],
         "These differ from it too: tracked changes or comments."),
        ([("word/settings.xml", "</w:rsids>", "</w:rsids><w:evenAndOddHeaders/>")],
         "These differ from it too: other parts (word/settings.xml)."),
        ([(DOC, TABLE, f"<w:sdt>{TABLE}</w:sdt>")],
         "These differ from it too: things in the body that are neither words nor formatting."),
        ([(DOC, '<w:headerReference w:type="default" r:id="rHead"/>', "")],
         "These differ from it too: which headers or footers the pages use."),
        ([(HEAD, "Fenwick and Reeve", "Reeve"), (NOTES, "at the gate", "at the wall")],
         "These differ from it too: footnote or endnote words; header or footer words."),
    ],
)  # fmt: skip
def test_any_other_is_sent_back_once_in_a_line_that_names_what_differs_then_passed(
    tmp_path: Path, changes: list[tuple[str, str, str]], named: str
) -> None:
    """FALSIFIER: ask that our format check failed on the live file, or list what may change, and a look the firm asked
    for is refused every time."""
    got = _run(tmp_path, _with(*changes))
    (told,) = got["findings"]
    assert told["code"] == "body_words_unchanged"
    assert told["say"] == f"The body's words are the same as the live file. {named} {ASKS}"
    for _ in range(2):  # the lead's own check, then the one before filing
        got = _run(tmp_path, _with(*changes))
        assert got["ok"] is True and "body_words_unchanged" in {n["code"] for n in got["notes"]}


@pytest.mark.parametrize(
    "change", [("Signed", "Signed here"), (_p("Signed"), _p("Signed") + "<w:p/>")], ids=["a word", "a blank paragraph"]
)
def test_a_revision_of_the_bodys_paragraphs_goes_the_way_it_went(tmp_path: Path, change: tuple[str, str]) -> None:
    assert look_only.line(_with((DOC, *change)), LIVE) is None
    codes = {f["code"] for f in _run(tmp_path, _with((DOC, *change)))["findings"]}
    assert not codes & {look_only.LOOK_ONLY, look_only.NOTHING}
