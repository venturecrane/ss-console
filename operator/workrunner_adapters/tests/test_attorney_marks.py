"""``row_tools check`` says where a finished Word document has another attorney's name or details, or ones left from
the example it was copied from (attorney_marks.py). Every person, number and address is invented; no seat is reached."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.chosen import CHOICE
from workrunner_adapters import attorney_marks, result_check, result_format, row_tools
from workrunner_adapters.tests.test_library_lead import ROW, SHAPE, _asks, _Firm
from workrunner_adapters.tests.test_library_lead import _run as _library

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)
ROSTER = json.dumps(
    {
        "schema_version": 1,
        "attorneys": [
            {
                "name": "Ann Roe",
                "emails": ["ann@firm.example"],
                "bar_number": "700001",
                "caption_block": ["Ann Q. Roe, Esq. (SBN 700001)", "Tel: (555) 010-4000", "Direct: (555) 010-4001"],
                "signs": {"demand": {"signer": "Ann Q. Roe", "title": "Attorney", "initials": "AR:kt"}},
            },
            {
                "name": "Lee Park",
                "emails": ["lee@firm.example"],
                "bar_number": "700002",
                "caption_block": ["Lee Park, Esq. (SBN 700002)", "Tel: (555) 010-4000"],
                "signs": {"demand": {"signer": "Lee Park", "title": "Attorney", "initials": "LP:kt"}},
            },
        ],
    }
).encode()


def _p(*lines: str) -> str:
    """One paragraph; a line break between its lines, and each word its own run."""
    runs = "<w:r><w:br/></w:r>".join(
        "".join(f'<w:r><w:t xml:space="preserve">{word} </w:t></w:r>' for word in line.split(" ")) for line in lines
    )
    return f"<w:p>{runs}</w:p>"


def _box(line: str) -> str:
    held = f"<w:txbxContent>{_p(line)}</w:txbxContent>"
    return (
        f'<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps">{held}</mc:Choice>'
        f"<mc:Fallback>{held}</mc:Fallback></mc:AlternateContent></w:r></w:p>"
    )


def _table(line: str) -> str:
    return f"<w:tbl><w:tr><w:tc>{_p(line)}</w:tc></w:tr></w:tbl>"


def _docx(body: str, header: str = "", footer: str = "") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}</w:body></w:document>")
        z.writestr("word/header1.xml", f"<w:hdr {NS}>{header or _p('')}</w:hdr>")
        z.writestr("word/footer1.xml", f"<w:ftr {NS}>{footer or _p('')}</w:ftr>")
    return out.getvalue()


def _home(tmp: Path, who: dict[str, Any] | None, example: bytes | None = None, roster: bytes | None = ROSTER) -> Path:
    home = tmp / "row"
    folder = home / "library" / "demand" / "examples"
    folder.mkdir(parents=True)
    (folder / CHOICE).write_text(json.dumps({"attorney": who or {}}))
    if example is not None:
        (folder / "one.docx").write_bytes(example)
    if roster is not None:
        attorney_marks.keep(home, {"attorneys": attorney_marks.people(roster)})
    return home


def _look(home: Path, data: bytes) -> tuple[list[tuple[Any, ...]], list[str]]:
    notes, lines = attorney_marks.look(home, {}, [("Letter.docx", data)])
    return [(n["code"], n.get("who"), n.get("what"), n.get("at")) for n in notes], lines


LEE = {"key": "lee park", "name": "Lee Park", "source": "lead"}
MINE, LEFT = attorney_marks.NAMED, attorney_marks.LEFT


@pytest.mark.parametrize(
    ("made", "at"),
    [
        (lambda line: _docx(_p("Dear Sir:") + _p(line)), "body 2"),
        (lambda line: _docx(_table(line)), "body 1"),
        (lambda line: _docx(_p("Dear Sir:") + _box(line)), "body 2"),
        (lambda line: _docx(_p("Dear Sir:"), header=_p(line)), "header 1"),
        (lambda line: _docx(_p("Dear Sir:"), footer=_table(line)), "footer 1"),
        (lambda line: _docx(_p("Yours truly,", line, "Attorney")), "body 1"),
    ],
    ids=["body", "table", "text box", "header", "footer", "a line of a signature"],
)
@pytest.mark.parametrize(
    ("line", "what"),
    [
        ("ANN ROE, ESQ.", "name"),
        ("Ann Quinn Roe", "name"),
        ("Ms. Roe", "surname alone"),
        ("State Bar No. 700001", "bar number"),
        ("Ann@Firm.example", "email address"),
        ("555.010.4001", "phone number"),
    ],
)
def test_another_attorneys_name_or_detail_is_said_wherever_it_stands(
    tmp_path: Path, made: Any, at: str, line: str, what: str
) -> None:
    """FALSIFIER: read the body's own paragraphs only and the table, the box, the header and the footer pass."""
    found, lines = _look(_home(tmp_path, LEE), made(line))
    assert found == [(MINE, "Ann Roe", what, [at])]
    assert lines == [f"ATTORNEY in Letter.docx: Ann Roe's {what}; signs: Lee Park; {at}: {line}"]


def test_the_signers_own_and_what_the_attorneys_share_name_nobody_else(tmp_path: Path) -> None:
    own = _p("Lee Park", "SBN 700002", "lee@firm.example", "(555) 010-4000", "LP:kt")
    example = _docx(_p("LEE PARK") + _p("SBN 700002") + _p("lee@firm.example"))
    assert _look(_home(tmp_path, LEE, example), _docx(own)) == ([], [])


def test_what_the_example_has_too_is_said_once_for_each_value_initials_by_that_alone(tmp_path: Path) -> None:
    """The roster gives names and addresses only, so the rest is the document beside the example it was copied from."""
    thin = json.loads(ROSTER)
    thin["attorneys"] = [{k: a[k] for k in ("name", "emails")} for a in thin["attorneys"]]
    example = _docx(
        _p("SBN 700001") + _p("AR:kt") + _p("Claim 55-0199"), header=_p("555-010-7777"), footer=_p("555-010-7777")
    )
    made = _docx(
        _p("(SBN: 700001)") + _p("Yours,", "AR:kt") + _p("ZZ:qq") + _p("AR kt"),
        header=_p("(555) 010-7777"),
        footer=_p("(555) 010-7777"),
    )
    home = _home(tmp_path, LEE, example, json.dumps(thin).encode())
    found, lines = _look(home, made)
    assert found == [
        (LEFT, None, "bar number", ["body 1"]),
        (LEFT, None, "initials", ["body 2"]),
        (LEFT, None, "phone number", ["header 1", "footer 1"]),
    ]
    assert "left from the example demand/one.docx: check it's the signer's (Lee Park); body 2: AR:kt" in lines[1]
    # Without the example, initials are looked for nowhere.
    (home / "library" / "demand" / "examples" / "one.docx").unlink()
    assert _look(home, made) == ([], [])


@pytest.mark.parametrize("who", [None, {"hold": "attorney_not_rostered", "name": "Kit Moss"}])
def test_with_no_signer_known_it_says_so_once_and_still_compares(tmp_path: Path, who: dict[str, Any] | None) -> None:
    home = _home(tmp_path, who, _docx(_p("AR:kt")))
    found, lines = _look(home, _docx(_p("Lee Park") + _p("AR:kt")))
    assert found == [(MINE, "Lee Park", "name", ["body 1"]), (LEFT, None, "initials", ["body 2"])]
    assert lines[0].startswith("WHO SIGNS IS NOT SETTLED") and "signs: not settled" in lines[1] and len(lines) == 3


def test_a_firm_whose_attorneys_were_not_read_is_said_and_still_compared(tmp_path: Path) -> None:
    home = _home(tmp_path, LEE, _docx(_p("AR:kt")), roster=None)
    found, lines = _look(home, _docx(_p("Ann Roe") + _p("AR:kt")))
    assert found == [(LEFT, None, "initials", ["body 2"])] and "WERE NOT READ" in lines[0]


def test_a_part_that_cannot_be_read_is_said_and_never_taken_for_nobody_named(tmp_path: Path) -> None:
    notes, lines = attorney_marks.look(_home(tmp_path, LEE), {}, [("Letter.docx", _docx(_p("x"), header="<w:p>"))])
    assert [n["code"] for n in notes] == [attorney_marks.UNCHECKED] and len(lines) == 1


def test_a_crash_is_a_note_and_never_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attorney_marks, "_laid_out", lambda *_a: 1 / 0)
    notes, lines = attorney_marks.look(_home(tmp_path, LEE), {}, [("Letter.docx", _docx(_p("x")))])
    assert [n["code"] for n in notes] == [attorney_marks.UNCHECKED] and len(lines) == 1


@pytest.mark.parametrize(("signer", "others"), [("Lee Park", "Ann Roe"), ("Ann Roe", "Lee Park"), ("", "Lee Park")])
def test_the_lead_names_the_signer_to_library_and_check_prints_the_other_and_keeps_no_words_of_the_document(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch, signer: str, others: str
) -> None:
    """The live calls: ``library --for`` settles the signer and saves the roster it read, ``check`` reads both. With no
    ``--for``, the sender's own document. FALSIFIER: take the matter's attorney, and the signer is told of themselves."""
    monkeypatch.setattr(result_format, "render", lambda _d: [])
    monkeypatch.setattr(_Firm, "_read_file", lambda _s, path: ROSTER if path.endswith("attorneys.json") else None)
    _asks(tmp_path, "ann@firm.example", "Please draft it.")
    end, _out, _folder, _ex, _others = _library(tmp_path, _Firm("Lee Park", SHAPE), capsys, signer)
    assert end != "0"
    home = tmp_path / "workrunner" / ROW
    (tmp_path / "Letter.docx").write_bytes(_docx(_p("The kettle boiled dry.") + _p("Ann Roe and Lee Park, kettles")))
    (tmp_path / "result.json").write_text(
        json.dumps({"form": "new_document", "files": [{"path": str(tmp_path / "Letter.docx")}]})
    )
    row = {"id": ROW, "matter_id": "m-1", "envelope": {"lane": "drafting"}}
    row_tools.check(home, row, tmp_path / "result.json")
    said = [x for x in capsys.readouterr().out.splitlines() if x.startswith("ATTORNEY in")]
    assert len(said) == 1 and f"{others}'s name; signs: {signer or 'Ann Roe'}; body 2" in said[0]
    kept = (home / result_check.CHECK_JSON).read_text()
    (note,) = [n for n in json.loads(kept)["notes"] if n["code"] == MINE]
    assert note == {"code": MINE, "file": "Letter.docx", "who": others, "what": "name", "at": ["body 2"],
                    "signer": signer or "Ann Roe"}  # fmt: skip
    assert "kettle" not in kept and not [f for f in json.loads(kept)["findings"] if f["code"] == MINE]
