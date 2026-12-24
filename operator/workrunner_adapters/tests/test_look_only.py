"""A new version whose body says what the live file says (workrunner_adapters/look_only.py), through result_check
``run``: told to the lead once in a line that names what differs, then passed; refused only when nothing differs. One
invented letter with a header, its logo, a footnote, a comment and a table."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import look_only, result_check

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


def _run(tmp_path: Path, new: bytes, was: bytes | None = None) -> dict[str, Any]:
    home = tmp_path / "workrunner" / "owed-1"
    live = home / "case-files" / "files"
    live.mkdir(parents=True, exist_ok=True)
    (live / "f1 Letter.docx").write_bytes(LIVE if was is None else was)
    made = tmp_path / "new.docx"
    made.write_bytes(new)
    row = {"id": "owed-1", "matter_id": "m-1", "envelope": {"lane": "drafting"}}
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


# -- a field's lock and the settings the library's re-clean removes are not the paper's look (2026-12-23) -----------

FIELD = '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
RESETTABLE = {**PARTS,
              HEAD: PARTS[HEAD].replace("</w:hdr>", f"<w:p>{FIELD}</w:p></w:hdr>"),
              "word/settings.xml": PARTS["word/settings.xml"].replace(
                  "</w:settings>", '<w:attachedTemplate r:id="rT"/><w:mailMerge><w:mainDocumentType w:val="formLetters"/>'
                  '</w:mailMerge><w:docVars><w:docVar w:name="Invented" w:val="x"/></w:docVars></w:settings>')}  # fmt: skip


def _reset(parts: dict[str, str]) -> dict[str, str]:
    """A file as the library's re-clean leaves it, built here by hand: each field in a header locked and marked to
    update, the document variables, attached template and mail merge gone from its settings."""
    settings = parts["word/settings.xml"]
    cut = settings.index("<w:attachedTemplate"), settings.index("</w:settings>")
    return {**parts, HEAD: parts[HEAD].replace("<w:fldSimple ", '<w:fldSimple w:fldLock="1" w:dirty="true" '),
            "word/settings.xml": settings[: cut[0]] + settings[cut[1]:]}  # fmt: skip


def _parts_read(data: bytes, *, reclean: bool) -> dict[str, str]:
    f = look_only._File(data)  # pyright: ignore[reportPrivateUsage]
    return {n: look_only._xml(r, reclean=reclean) for n, r in f.roots.items()}  # pyright: ignore[reportPrivateUsage]


def test_a_file_and_its_re_cleaned_twin_read_the_same_only_when_the_reader_is_asked_to() -> None:
    """FALSIFIER: keep a field's lock or the settings the re-clean removes under ``reclean`` and the twin differs."""
    was, now = _file(RESETTABLE), _file(_reset(RESETTABLE))
    assert was != now and _parts_read(now, reclean=True) == _parts_read(was, reclean=True)
    assert _parts_read(now, reclean=False) != _parts_read(was, reclean=False)


def test_the_revision_check_still_sees_a_field_lock_and_the_re_cleaned_settings() -> None:
    """The revision check reads with the default: its verdict on a twin is the one it gave before the parameter."""
    for changed in ({**RESETTABLE, "word/settings.xml": _reset(RESETTABLE)["word/settings.xml"]},
                    {**RESETTABLE, HEAD: _reset(RESETTABLE)[HEAD]}):  # fmt: skip
        assert look_only.line(_file(changed), _file(RESETTABLE)) != ""
    assert look_only.line(_file(RESETTABLE), _file(RESETTABLE)) == ""


def test_a_re_cleaned_twin_that_also_differs_in_a_real_look_part_still_differs() -> None:
    restyled = {**_reset(RESETTABLE), "word/styles.xml": PARTS["word/styles.xml"].replace(
        "<w:docDefaults/>", "<w:docDefaults><w:rPrDefault/></w:docDefaults>")}  # fmt: skip
    assert _parts_read(_file(restyled), reclean=True) != _parts_read(_file(RESETTABLE), reclean=True)
    assert look_only.line(_file(restyled), _file(RESETTABLE)) == (
        "The body's words are the same as the live file. These differ from it too: header or footer content; other "
        "parts (word/settings.xml). Confirm that is what was asked, or put it back."
    )


def _settings_without(parts: dict[str, str], tag: str) -> dict[str, str]:
    settings = parts["word/settings.xml"]
    start = settings.index(f"<w:{tag}")
    end = settings.index(f"</w:{tag}>", start) + len(f"</w:{tag}>") if f"</w:{tag}>" in settings else (
        settings.index("/>", start) + 2)  # fmt: skip
    return {**parts, "word/settings.xml": settings[:start] + settings[end:]}


@pytest.mark.parametrize("revised", [
    _settings_without(RESETTABLE, "mailMerge"),
    _settings_without(RESETTABLE, "attachedTemplate"),
    {**RESETTABLE, HEAD: RESETTABLE[HEAD].replace("<w:fldSimple ", '<w:fldSimple w:dirty="true" ')},
], ids=["mail merge removed", "template unlinked", "field set to update"])  # fmt: skip
def test_a_revision_that_only_drops_a_mail_merge_a_template_or_sets_a_field_to_update_goes_as_on_main(
    tmp_path: Path, revised: dict[str, str]
) -> None:
    """Pinned to main's verdict (2026-12-23): told once that only the look changed, then passed, never refused as
    nothing restyled. FALSIFIER: make the default reader leave these marks out and the lead is refused every time."""
    was = _file(RESETTABLE)
    first = {f["code"] for f in _run(tmp_path, _file(revised), was)["findings"]}
    again = {f["code"] for f in _run(tmp_path, _file(revised), was)["findings"]}
    assert look_only.LOOK_ONLY in first and look_only.NOTHING not in first
    assert not again & {look_only.LOOK_ONLY, look_only.NOTHING}
