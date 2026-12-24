"""What each drafted file began from, recorded by code in ``build.json`` (workrunner_adapters/document_start.py). Every
Word file is built here from parts, every name and word in it invented; no seat or model is reached."""

from __future__ import annotations

import base64
import fcntl
import hashlib
import io
import json
import re
import threading
import zipfile
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import document_start as D
from workrunner_adapters import row_tools
from workrunner_adapters.tests.test_library_lead import ANN, FROG, LEE, RFA, RFP, ROW, SROG, _run, _Seat

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = f'xmlns:w="{W}" xmlns:r="{REL}"'

# -- the kit: a Word file of one look ----------------------------------------------------------------------------

#: Each look: its font, its size, its line spacing and the words of its header. Two looks share the styles every
#: Word file has (``COMMON``) and nothing else.
LOOKS = {"firm": ("Garamond", 24, 480, "Quill and Fern"), "lee": ("Palatino", 22, 360, "Lee Park, Esq."),
         "kit": ("Cambria", 26, 240, "Kit Moss"), "ann": ("Georgia", 24, 276, "Ann Roe")}  # fmt: skip
COMMON = ('<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default '
          'Paragraph Font"/></w:style><w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name '
          'w:val="Normal Table"/></w:style><w:style w:type="numbering" w:default="1" w:styleId="NoList"><w:name '
          'w:val="No List"/></w:style>')  # fmt: skip


def _style(sid: str, font: str, size: int, line: int) -> str:
    return (f'<w:style w:type="paragraph" w:styleId="{sid}" w:rsidR="00C0FFEE"><w:name w:val="{sid}"/><w:pPr>'
            f'<w:spacing w:line="{line}"/></w:pPr><w:rPr><w:rFonts w:ascii="{font}"/><w:sz w:val="{size}"/></w:rPr>'
            "</w:style>")  # fmt: skip


def _parts(look: str, body: list[str], rsid: str = "00A1", added: str = "") -> dict[str, str]:
    font, size, line, head = LOOKS[look]
    styles = "".join(_style(s, font, size + i, line) for i, s in enumerate(("Normal", "Heading1", "Heading2",
                     "Caption", "Signature", "Footer", "Header", "Title")))  # fmt: skip
    p = '<w:p w:rsidR="{r}"><w:pPr><w:pStyle w:val="Normal"/></w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>'
    return {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "_rels/.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f"<w:document {NS}><w:body>{''.join(p.format(r=rsid, t=t) for t in body)}"
        '<w:sectPr><w:headerReference w:type="default" r:id="rH"/></w:sectPr></w:body></w:document>',
        "word/styles.xml": f'<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}"/></w:rPr>'
        f"</w:rPrDefault></w:docDefaults>{COMMON}{styles}{added}</w:styles>",
        "word/theme/theme1.xml": f'<a:theme xmlns:a="{A}" name="{look}"><a:themeElements><a:fontScheme name="{font}">'
        f'<a:majorFont><a:latin typeface="{font}"/></a:majorFont></a:fontScheme></a:themeElements><a:objectDefaults/>'
        "</a:theme>",
        "word/numbering.xml": f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:ind '
        f'w:left="{line}"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>',
        "word/header1.xml": f'<w:hdr {NS}><w:p w:rsidR="{rsid}"><w:r><w:t>{head}</w:t></w:r></w:p><w:p><w:fldSimple '
        'w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:hdr>',
        "word/footer1.xml": f"<w:ftr {NS}><w:p><w:r><w:t>{head} | {size}</w:t></w:r></w:p></w:ftr>",
        "word/settings.xml": f'<w:settings {NS}><w:zoom w:percent="100"/><w:rsids><w:rsid w:val="{rsid}"/></w:rsids>'
        '<w:docVars><w:docVar w:name="Invented" w:val="1"/></w:docVars></w:settings>',
        "docProps/core.xml": "<kept>made on a day</kept>",
    }


def _zip(parts: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


def word(look: str, body: list[str] | None = None, **kw: Any) -> bytes:
    return _zip(_parts(look, body if body is not None else [f"{look} paragraph {i}" for i in range(6)], **kw))


def drafted(look: str, body: list[str] | None = None) -> bytes:
    """A draft begun from a ``look`` file: its body rewritten, a style added, every revision id another."""
    added = '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/></w:style>'
    return word(look, body or ["The tide came in.", "Signed"], rsid="00DD", added=added)


def resaved(data: bytes) -> bytes:
    """The same file as another program saves it: an XML declaration, other quotes, revision ids renumbered, the
    parts in another order, the package's record of when it was saved another."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
        for name in reversed(z.namelist()):
            text = z.read(name).decode()
            text = re.sub(r'w:rsid(\w*)="[^"]+"', r"w:rsid\1='00FACE'", text).replace("<w:rsid w:val", "<w:rsid  w:val")
            text = text.replace("made on a day", "saved another day")
            o.writestr(name, ("<?xml version='1.0' encoding='UTF-8'?>\n" if text.startswith("<") else "") + text)
    return out.getvalue()


def recleaned(data: bytes) -> bytes:
    """The same file after the library's re-clean, built here by hand: its header's fields locked and marked to
    update, its document variables gone."""
    parts = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            parts[name] = z.read(name).decode()
    parts["word/header1.xml"] = parts["word/header1.xml"].replace(
        "<w:fldSimple ", '<w:fldSimple w:fldLock="1" w:dirty="1" '
    )
    parts["word/settings.xml"] = re.sub(r"<w:docVars>.*</w:docVars>", "", parts["word/settings.xml"])
    return _zip(parts)


def _e(data: bytes, set_type: str | None, attorney: str | None) -> dict[str, Any]:
    return {"data": base64.b64encode(data).decode(), "set_type": set_type, "attorney": attorney}


def _home(tmp: Path) -> Path:
    return tmp / "workrunner" / ROW


def _draft(home: Path, data: bytes, name: str = "Response.docx") -> Path:
    path = home / "work" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _files(home: Path) -> list[dict[str, Any]]:
    return json.loads((home / D.BUILD).read_text())["files"]


#: The measured shape (test_library_lead ``SHAPE``) with Word files: the firm's form-interrogatories example (the
#: same bytes held by Lee Park too), and the three other kinds of set by Lee Park and Kit Moss.
SHAPE = [_e(word("firm"), FROG, None), _e(word("firm"), FROG, "lee park"),
         *(_e(word(w, [f"{w} {t} {i}" for i in range(4)]), t, k) for t in (RFA, RFP, SROG)
           for w, k in (("lee", "lee park"), ("kit", "kit moss")))]  # fmt: skip


# -- the threshold, measured ---------------------------------------------------------------------------------------


def test_the_line_sits_between_a_draft_and_its_file_and_any_two_other_files() -> None:
    """FALSIFIER: set the line above a draft's share with the file it began from, or below two other files' share."""
    for look in LOOKS:
        assert D.share(D.look(drafted(look)), D.look(word(look))) >= D.MATCH_SHARE
        assert D.share(D.look(resaved(drafted(look))), D.look(word(look))) >= D.MATCH_SHARE
        for other in LOOKS:
            if other != look:
                assert D.share(D.look(drafted(look)), D.look(word(other))) < D.MATCH_SHARE
    assert D.MATCH_SHARE == Fraction(7, 10)


def test_a_file_and_its_re_cleaned_twin_are_one_look() -> None:
    """The library's re-clean locks a header's fields and drops the document variables: a draft begun from the file
    before it still began from it after (look_only drops both)."""
    a = word("firm")
    assert recleaned(a) != a and D.look(recleaned(a)).items == D.look(a).items
    assert D.look(word("lee")).items != D.look(a).items  # a real look part still differs


# -- the pick -------------------------------------------------------------------------------------------------------


def _rows(xs: list[tuple[str, Any, str]]) -> list[dict[str, Any]]:
    return [{"name": n, "set_type": s, "tier": t} for n, s, t in xs]


def _c(examples: list[tuple[str, Any, str]], base: tuple[tuple[str, Any, str], ...] = ()) -> dict[str, Any]:
    rows = _rows
    return {
        "examples": rows(examples),
        "base": rows(list(base)),
        "others": [{"name": "o.docx", "tier": "other_attorney"}],
    }


@pytest.mark.parametrize(
    ("choice", "want"),
    [
        (_c([("a.docx", RFA, "attorney")]), [(RFA, D.SIGNER, "a.docx")]),
        (_c([("a.docx", None, "attorney_any_set")]), [(None, D.SIGNER, "a.docx")]),
        (_c([("f.docx", RFA, "firm"), ("g.docx", RFP, "firm_any_set"), ("h.docx", SROG, "other_set_type")]),
         [(RFA, D.FIRM, "f.docx"), (RFP, D.FIRM, "g.docx"), (SROG, D.FIRM, "h.docx")]),
        (_c([], (("base - firm - 1.docx", None, "firm"),)), [(None, D.FORM, "base - firm - 1.docx")]),
        (_c([]), [(None, D.NONE, "")]),
        (_c([("example - any set - lee park - 1.docx", None, ""), ("example - any set - firm - 2.docx", None, "")]),
         [(None, D.FIRM, "example - any set - firm - 2.docx")]),
        (_c([("example - any set - lee park - 1.docx", None, "")]), [(None, D.ANY_ATTORNEY, "example - any set - lee park - 1.docx")]),
    ],
    ids=["signer", "signer any set", "firm tiers", "form", "nothing", "no signer: firm first", "no signer: an attorney"],
)  # fmt: skip
def test_each_kind_of_set_starts_from_the_nearest_paper_and_never_from_others(
    choice: dict[str, Any], want: list[Any]
) -> None:
    assert [(s.set_type, s.source, s.name) for s in D.start(choice)] == want


def test_an_unlisted_kind_is_a_kind_like_any_other() -> None:
    assert D.listed("discovery_response") and D.listed("demand_letter.invented_variant")
    assert not D.listed("invented_kind_nobody_lists")


# -- row_tools library, then a draft bound -------------------------------------------------------------------------


def test_the_measured_shape_end_to_end(tmp_path: Path, capsys: Any) -> None:
    """Ann Roe has no example: every kind of set starts from the firm's one, said once, and a draft begun from it is
    bound to it; one begun from another attorney's paper is bound to that paper, a fact the control reports."""
    end, out, folder, examples, _others = _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    home = _home(tmp_path)
    (name,) = examples
    start = folder / "examples" / name
    assert end == "7" and [x for x in out if x.startswith("START FROM")] == [f"START FROM {start}"]
    (laid,) = json.loads((home / D.BUILD).read_text())["laid"]
    assert (laid["slot"], laid["listed"], laid["signer"], laid["signer_why"]) == (
        "discovery_response",
        True,
        "Ann Roe",
        "matter",
    )
    assert {(s["set_type"], s["from"], s["starting"]) for s in laid["starts"]} == {
        (t, D.FIRM, str(start.relative_to(home))) for t in (FROG, RFA, RFP, SROG)}  # fmt: skip
    mine, theirs = _draft(home, drafted("firm")), _draft(home, drafted("kit"), "Other.docx")
    D.bind(
        home, {"form": "new_document", "files": [{"path": str(mine), "name": "Response.docx"}, {"path": str(theirs)}]}
    )
    one, two = _files(home)
    assert (one["name"], one["started"], one["starting"], one["tied"]) == (
        "Response.docx",
        D.MATCHED,
        str(start.relative_to(home)),
        False,
    )
    assert one["starting_sha256"] == hashlib.sha256(start.read_bytes()).hexdigest()
    assert two["started"] == D.MATCHED and two["starting"].startswith("library/discovery_response/others/")


def test_a_draft_from_a_blank_document_beside_a_full_shelf_began_from_none_of_it(tmp_path: Path, capsys: Any) -> None:
    _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    home = _home(tmp_path)
    blank = _draft(home, _zip({**_parts("ann", ["Nothing borrowed."])}))
    D.bind(home, {"files": [{"path": str(blank)}]})
    (got,) = _files(home)
    assert (got["started"], got["starting"]) == (D.NOT_MATCHED, None) and got["examples"]


def test_two_examples_of_one_template_tie_to_the_pick_then_to_the_body(tmp_path: Path, capsys: Any) -> None:
    one, two = word("lee", ["First matter's words."]), word("lee", ["Second matter's words.", "Kept line."])
    _run(tmp_path, _Seat(LEE, [_e(one, RFA, "lee park"), _e(two, RFA, "lee park")]), capsys)
    home = _home(tmp_path)
    (laid,) = json.loads((home / D.BUILD).read_text())["laid"]
    D.bind(home, {"files": [{"path": str(_draft(home, drafted("lee", ["Kept line."])))}]})
    (got,) = _files(home)
    assert got["tied"] is True and got["starting"] == laid["starts"][0]["starting"]
    # Neither laid as a start: the one sharing body paragraphs wins.
    shelf = home / "inputs" / "examples"
    shelf.mkdir(parents=True)
    for i, data in enumerate((one, two)):
        (shelf / f"e{i}.docx").write_bytes(data)
    (home / D.BUILD).write_text(json.dumps({"version": 1, "laid": [], "files": []}))
    for p in (home / "library").rglob("*.docx"):
        p.unlink()
    D.bind(home, {"files": [{"path": str(_draft(home, drafted("lee", ["Kept line."])))}]})
    (got,) = _files(home)
    assert got["tied"] is True and got["starting"] == "inputs/examples/e1.docx"


def test_an_empty_slot_says_nothing_was_laid_and_a_draft_beside_it_began_from_none(tmp_path: Path, capsys: Any) -> None:
    end, out, *_x = _run(tmp_path, _Seat(ANN, []), capsys)
    home = _home(tmp_path)
    assert end == "0 empty_slot" and "NOTHING LAID TO START FROM under discovery_response" in out
    (laid,) = json.loads((home / D.BUILD).read_text())["laid"]
    assert laid["starts"] == [{"set_type": None, "from": D.NONE, "sha256": None, "starting": None}]
    D.bind(home, {"files": [{"path": str(_draft(home, drafted("ann")))}]})
    assert _files(home)[0]["started"] == D.NONE


def test_a_slot_with_only_other_attorneys_papers_is_no_start_but_a_draft_from_one_is_known(
    tmp_path: Path, capsys: Any
) -> None:
    """A variation the build was not made from: nothing the signer or the firm has, only others/."""
    _end, out, _folder, examples, others = _run(
        tmp_path, _Seat(ANN, [_e(word("kit"), None, "kit moss")], kind="memo"), capsys
    )
    home = _home(tmp_path)
    assert examples == {} and others and "NOTHING LAID TO START FROM under memo" in out
    D.bind(home, {"files": [{"path": str(_draft(home, resaved(drafted("kit"))))}]})
    (got,) = _files(home)
    assert got["started"] == D.MATCHED and "/others/" in got["starting"]


def test_library_again_for_another_signer_makes_the_bound_start_stale_then_binds_anew(
    tmp_path: Path, capsys: Any
) -> None:
    entries = [_e(word("firm"), RFA, None), _e(word("lee"), RFA, "lee park")]
    seat = _Seat(ANN, entries)
    _run(tmp_path, seat, capsys)
    home = _home(tmp_path)
    result = {"files": [{"path": str(_draft(home, drafted("lee")))}]}
    D.bind(home, result)
    assert _files(home)[0]["started"] == D.NOT_MATCHED  # Ann was given the firm's; this draft is Lee's look
    D.bind(home, {"files": [{"path": str(_draft(home, drafted("firm"), "F.docx"))}]})
    assert _files(home)[0]["started"] == D.MATCHED
    seat.whose = LEE
    _run(tmp_path, seat, capsys, signer="Lee Park")
    (gone,) = _files(home)
    assert (gone["started"], gone["starting"]) == (D.STALE, None)  # the firm's file is no longer laid
    assert all((home / p).is_file() for p in gone["examples"])
    D.bind(home, result)
    (got,) = _files(home)
    assert got["started"] == D.MATCHED and "lee park" in got["starting"]


class _Unread(_Seat):
    """The seat's library answer did not come back readable."""

    def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
        return type("Done", (), {"stdout": b'@@SEAT@@{"ok": false, "error": "timeout"}', "returncode": 0})()


def test_a_library_that_could_not_be_read_says_no_start_and_reads_no_earlier_choice(
    tmp_path: Path, capsys: Any
) -> None:
    """The call's last word is that it could not read the library: no start line before it, and the choice an
    earlier call left in the folder is not taken as this call's. FALSIFIER: record before reading the ending."""
    _run(tmp_path, _Seat(ANN, [_e(word("firm"), RFA, None)]), capsys)
    home = _home(tmp_path)
    assert D.read(home)["laid"][0]["starts"][0]["starting"]
    end, lines, *_ = _run(tmp_path, _Unread(ANN, [_e(word("firm"), RFA, None)]), capsys)
    assert end.startswith("library_")
    assert not [x for x in lines if x.startswith(("START FROM", "NOTHING LAID TO START FROM"))]
    (laid,) = D.read(home)["laid"]
    assert (laid["starts"], laid["signer_why"]) == ([], "unread")


def _reads(monkeypatch: Any) -> list[str]:
    """Every part a Word file's reader takes out of its zip, by name."""
    seen: list[str] = []
    real = zipfile.ZipFile.read

    def read(self: zipfile.ZipFile, name: Any, pwd: Any = None) -> bytes:
        seen.append(name if isinstance(name, str) else name.filename)
        return real(self, name, pwd)

    monkeypatch.setattr(zipfile.ZipFile, "read", read)
    return seen


def test_a_part_over_the_cap_is_never_read_and_only_look_parts_are(monkeypatch: Any) -> None:
    """FALSIFIER: read a part before its size is held to the cap, or read every part, and the oversized one is read."""
    from packs.law_ca.documents import word_parts

    from workrunner_adapters import look_only

    buf = io.BytesIO(word("firm"))
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("word/media/huge.bin", b"x" * 4096)
        z.writestr("word/header9.xml", f'<w:hdr xmlns:w="{W}">' + "<w:p/>" * 400 + "</w:hdr>")
    big = buf.getvalue()
    monkeypatch.setattr(word_parts, "MAX_PART_BYTES", 2048)
    seen = _reads(monkeypatch)
    got = D.look(big)
    assert got.items and "word/media/huge.bin" not in seen and "word/header9.xml" not in seen
    assert all(n.startswith((*D.LOOK_PARTS, "word/document.xml")) for n in seen)
    seen.clear()
    look_only._File(big)  # pyright: ignore[reportPrivateUsage]
    assert "word/media/huge.bin" not in seen and "word/header9.xml" not in seen


def test_past_the_read_budget_a_draft_not_yet_matched_is_unreadable_a_fact(tmp_path: Path, monkeypatch: Any) -> None:
    """The bind's reads are bounded: past the budget the draft is ``unreadable``, written down, nothing raised."""
    home = _home(tmp_path)
    (home / "case-files" / "files").mkdir(parents=True)
    (home / "case-files" / "files" / "f2 Letter.docx").write_bytes(word("firm"))
    result = {"files": [{"path": str(_draft(home, drafted("firm")))}]}
    D.bind(home, result)
    assert _files(home)[0]["started"] == D.MATCHED
    monkeypatch.setattr(D, "READ_BUDGET", len(drafted("firm")) // 2)
    D.bind(home, result)
    assert _files(home)[0]["started"] == D.UNREADABLE


def test_the_matters_own_files_are_opened_only_when_the_library_matched_nothing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    home = _home(tmp_path)
    for where, data in (("library/rfa/examples/e.docx", word("firm")), ("case-files/files/f2 Old.docx", word("lee"))):
        (home / where).parent.mkdir(parents=True, exist_ok=True)
        (home / where).write_bytes(data)
    opened: list[str] = []
    real = D.look
    monkeypatch.setattr(D, "look", lambda src, budget=None: (opened.append(Path(str(src)).name), real(src, budget))[1])
    for draft, matter_read in ((drafted("firm"), False), (drafted("lee"), True)):
        opened.clear()
        D.bind(home, {"files": [{"path": str(_draft(home, draft))}]})
        assert _files(home)[0]["started"] == D.MATCHED and ("f2 Old.docx" in opened) is matter_read


def test_two_writers_at_once_lose_nothing(tmp_path: Path, capsys: Any) -> None:
    """Inside one writer's change the record's lock is held (a second cannot take it), and two writers that run
    together both land: a library call's slots and a bind's files."""
    _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    home = _home(tmp_path)
    held: list[bool] = []
    real = D.entries

    def entries(*a: Any) -> list[dict[str, Any]]:
        with open(home / D.LOCK, "a+") as other:
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except BlockingIOError:
                held.append(True)
        return real(*a)

    folder = home / "library" / "other_slot"
    (folder / "examples").mkdir(parents=True)
    result = {"files": [{"path": str(_draft(home, drafted("firm")))}]}
    import unittest.mock as mock

    with mock.patch.object(D, "entries", entries):
        threads = [threading.Thread(target=D.bind, args=(home, result)),
                   threading.Thread(target=D.note_laid, args=(home, "other", [("other_slot", folder)]))]  # fmt: skip
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    record = json.loads((home / D.BUILD).read_text())
    assert held == [True]
    assert {x["slot"] for x in record["laid"]} == {"discovery_response", "other_slot"} and len(record["files"]) == 1


# -- the other entries -----------------------------------------------------------------------------------------------


def _pdf(pages: int) -> bytes:
    """A PDF of ``pages`` pages any reader opens: its objects, and the table of where each begins."""
    kids = " ".join(f"{3 + n} 0 R" for n in range(pages))
    objs = ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{kids}]/Count {pages}>>",
            *["<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>"] * pages]  # fmt: skip
    out, at = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, 1):
        at.append(len(out))
        out += f"{n} 0 obj{body}endobj\n".encode()
    table = "".join(f"{x:010d} 00000 n \n" for x in at)
    tail = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n{table}trailer<</Size {len(objs) + 1}/Root 1 0 R>>\n"
    return out + tail.encode() + f"startxref\n{len(out)}\n%%EOF\n".encode()


PDF = _pdf(2)


def test_a_revision_and_an_exhibit_each_have_their_entry(tmp_path: Path) -> None:
    home = _home(tmp_path)
    built = home / "exhibits" / "B" / "Exhibit B.pdf"
    built.parent.mkdir(parents=True)
    built.write_bytes(PDF)
    pdf, rev = _draft(home, PDF, "Exhibit B - Invented.pdf"), _draft(home, drafted("firm"), "Letter v2.docx")
    D.bind(home, {"form": "revision", "files": [{"path": str(rev), "file_id": "f1"}, {"path": str(pdf)}]})
    one, two = _files(home)
    assert (one["exhibit"], one["started"], one["starting"]) == (False, D.REVISION, None)
    assert two == {"name": "Exhibit B - Invented.pdf", "exhibit": True, "sha256": hashlib.sha256(PDF).hexdigest(),
                   "mark": "B", "pages": 2}  # fmt: skip


def test_an_unreadable_file_and_an_old_row_with_no_record(tmp_path: Path) -> None:
    home = _home(tmp_path)
    (home / "inputs" / "examples").mkdir(parents=True)
    (home / "inputs" / "examples" / "x.docx").write_bytes(word("firm"))
    D.bind(home, {"files": [{"path": str(_draft(home, b"not a word file", "Bad.docx"))},
                            {"path": str(_draft(home, drafted("firm")))}]})  # fmt: skip
    bad, good = _files(home)
    assert bad["started"] == D.UNREADABLE and (good["started"], good["starting"]) == (
        D.MATCHED,
        "inputs/examples/x.docx",
    )


# -- what works today still works ------------------------------------------------------------------------------------


def test_the_library_lines_are_as_before_but_for_the_start_line(tmp_path: Path, capsys: Any, monkeypatch: Any) -> None:
    _e1, before, *_x = _run(tmp_path / "a", _Seat(ANN, SHAPE), capsys)
    monkeypatch.setattr(D, "note_laid", lambda *a, **k: [])
    _e2, without, *_y = _run(tmp_path / "b", _Seat(ANN, SHAPE), capsys)
    assert [x.replace(str(tmp_path / "a"), "") for x in before if not x.startswith("START FROM")] == [
        x.replace(str(tmp_path / "b"), "") for x in without]  # fmt: skip


def test_the_check_is_byte_for_byte_the_same_with_and_without_the_record(tmp_path: Path, monkeypatch: Any) -> None:
    """bind never changes the check's answer, nor refuses: not when it binds, not when it cannot."""
    from workrunner_adapters import result_check

    got = []
    for case in ("bound", "skipped", "broken"):
        home = tmp_path / case / ROW
        live = home / "case-files" / "files"
        live.mkdir(parents=True)
        (live / "f1 Letter.docx").write_bytes(word("firm"))
        new = _draft(home, drafted("firm"))
        if case == "skipped":
            monkeypatch.setattr(D, "bind", lambda *a: None)
        if case == "broken":
            monkeypatch.undo()
            monkeypatch.setattr(D, "entries", lambda *a: 1 / 0)
        said = home / "result.json"
        said.write_text(json.dumps({"form": "revision", "files": [{"path": str(new), "file_id": "f1"}]}))
        ended = row_tools.check(home, {"id": ROW, "matter_id": "m-1", "envelope": {"lane": "drafting"}}, said)
        got.append((ended, (home / result_check.CHECK_JSON).read_bytes().replace(str(tmp_path / case).encode(), b"")))
        monkeypatch.undo()
    assert got[0] == got[1] == got[2]
    assert (tmp_path / "bound" / ROW / D.BUILD).is_file() and not (tmp_path / "skipped" / ROW / D.BUILD).exists()


def test_a_row_holding_a_stale_entry_binds_and_its_check_goes_on_as_if_there_were_no_record(tmp_path: Path) -> None:
    """``stale``, like ``not_matched`` and ``unreadable``, is a fact the control is not shown as a hold: a row whose
    record holds one binds again, raises nothing, and its check ends exactly as a row with no record does."""
    from workrunner_adapters import result_check

    got, firm, lee, draft = [], word("firm"), word("lee"), drafted("firm")
    for case in ("stale", "none"):
        home = tmp_path / case / ROW
        live = home / "case-files" / "files"
        live.mkdir(parents=True)
        (live / "f1 Letter.docx").write_bytes(firm)
        new = _draft(home, draft)
        said = home / "result.json"
        said.write_text(json.dumps({"form": "revision", "files": [{"path": str(new), "file_id": "f1"}]}))
        if case == "stale":
            D.bind(home, {"files": [{"path": str(new)}]})
            assert _files(home)[0]["started"] == D.MATCHED
            (live / "f1 Letter.docx").write_bytes(lee)  # the start changed under it
            D.note_laid(home, "x", [])
            assert _files(home)[0]["started"] == D.STALE
            (live / "f1 Letter.docx").write_bytes(firm)  # the check compares with the same live file
        ended = row_tools.check(home, {"id": ROW, "matter_id": "m-1", "envelope": {"lane": "drafting"}}, said)
        got.append((ended, (home / result_check.CHECK_JSON).read_bytes().replace(str(tmp_path / case).encode(), b"")))
    assert got[0] == got[1]
    assert _files(tmp_path / "stale" / ROW)[0]["started"] == D.REVISION  # bound anew, nothing held


def test_the_record_is_in_the_form_the_job_runners_control_reads(tmp_path: Path, capsys: Any) -> None:
    """The keys and types its readers use, on branch feat/job-runner-control (887ae39fc), no code of it copied:
    control/items/reasoning_inputs.py:150-173 (``_paper``, ``papers``: ``files`` a list of objects by ``name``,
    ``base`` falsy or a file under the row home, ``examples`` files under it), control/items/code_inputs.py:80-97
    (``record``, ``built``, ``under``), control/items/code_look.py:87 (``starting`` falsy or a file under it) and
    :239-246 (``cover`` falsy or an object), packs/law_ca/control_pack.py:115 (``exhibit`` true, ``sha256``), and
    reasoning_inputs.py:154-155 (``pages`` an int, ``mark``)."""
    _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    home = _home(tmp_path)
    built = home / "exhibits" / "A" / "Exhibit A.pdf"
    built.parent.mkdir(parents=True)
    built.write_bytes(PDF)
    D.bind(home, {"files": [{"path": str(_draft(home, drafted("firm")))}, {"path": str(_draft(home, PDF, "Ex.pdf"))},
                            {"path": str(_draft(home, drafted("ann"), "Blank.docx"))}]})  # fmt: skip
    said = json.loads((home / D.BUILD).read_text())

    def under(p: str) -> bool:
        return (home / p).resolve().is_relative_to(home.resolve()) and (home / p).is_file()

    assert isinstance(said, dict) and isinstance(said["files"], list) and not said.get("cover")
    for e in said["files"]:
        assert isinstance(e, dict) and isinstance(e["name"], str) and isinstance(e["exhibit"], bool)
        if e["exhibit"]:
            assert isinstance(e["sha256"], str) and isinstance(e["mark"], str) and type(e["pages"]) is int
            continue
        assert not e.get("base") or under(e["base"])
        assert isinstance(e["examples"], list) and all(isinstance(p, str) and under(p) for p in e["examples"])
        assert not e.get("starting") or under(e["starting"])
    assert [e.get("starting") is not None for e in said["files"]] == [True, False, False]


def test_replay_writes_nothing_and_says_only_ids_counts_and_codes(tmp_path: Path, capsys: Any) -> None:
    _run(tmp_path, _Seat(ANN, SHAPE), capsys)
    home = _home(tmp_path)
    (home / D.BUILD).unlink()  # an old row: no record
    filed = home / "staged" / "filed"
    filed.mkdir(parents=True)
    data = drafted("firm", ["The Invented Response."])
    (filed / "k1-The Invented Response.docx").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    (home / "staged" / "held.json").write_text(
        json.dumps({"k1": {"sha256": sha, "kept": "k1-The Invented Response.docx"}})
    )
    (home / "staged" / "staged.json").write_text(json.dumps({"files": [{"name": "The Invented Response.docx",
                                                                        "sha256": sha, "kind": "new"}]}))  # fmt: skip
    (home / ".DELIVERED").write_text("2026-12-20\n")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert D.main(["replay", str(tmp_path / "workrunner")]) == 0
    out = capsys.readouterr().out
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before
    assert (
        out.splitlines()[0] == f"START {ROW} files=1 matched=1 not_matched=0 none=0 unreadable=0 revision=0 exhibit=0"
    )
    assert "FROM firm_example=4" in out and "Invented" not in out and ".docx" not in out
