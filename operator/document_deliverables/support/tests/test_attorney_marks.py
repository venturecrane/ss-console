"""``row_tools check`` says where a finished Word document has another attorney's name or details, or ones left from
the example it was copied from (attorney_marks.py). Every person, number and address is invented; no seat is reached."""

from __future__ import annotations

import io
import json
import zipfile
from html import escape
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.chosen import CHOICE
from document_deliverables.support import attorney_marks, lead_says, result_check, result_format, row_tools
from document_deliverables.support.tests.test_library_lead import ROW, SHAPE, _asks, _Firm
from document_deliverables.support.tests.test_library_lead import _run as _library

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
        "".join(f'<w:r><w:t xml:space="preserve">{escape(word)} </w:t></w:r>' for word in line.split(" "))
        for line in lines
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
        ("Ann Tamsin Roe", "name"),
        ("State Bar No. 700001", "bar number"),
        ("Ann@Firm.example", "email address"),
    ],
)
def test_another_attorneys_name_or_detail_is_said_wherever_it_stands(
    tmp_path: Path, made: Any, at: str, line: str, what: str
) -> None:
    """FALSIFIER: read the body's own paragraphs only and the table, the box, the header and the footer pass."""
    found, lines = _look(_home(tmp_path, LEE), made(line))
    assert found == [(MINE, "Ann Roe", [what], [at])]
    told = f"full name only: Ann Roe ({at})" if what == "name" else f"Ann Roe: {what}"
    assert lines == [f"ATTORNEY in Letter.docx: {told}; signs: Lee Park{'' if what == 'name' else f'; {at}'}"]


def test_the_signers_own_and_what_the_attorneys_share_name_nobody_else(tmp_path: Path) -> None:
    own = _p("Lee Park", "SBN 700002", "lee@firm.example", "(555) 010-4000", "LP:kt")
    example = _docx(_p("LEE PARK") + _p("SBN 700002") + _p("lee@firm.example"))
    assert _look(_home(tmp_path, LEE, example), _docx(own)) == ([], [])


@pytest.mark.parametrize("line", ["(555) 010-4000", "555.010.4001", "info@firm.example", "Roe & Park, LLP", "Dr. Roe"])
def test_what_is_the_firms_or_a_surname_alone_is_nobodys(tmp_path: Path, line: str) -> None:
    """The caption block's phone and fax, a general address, the firm's name: in the example beside the attorney's own
    name, and still never said. FALSIFIER: take a caption block's numbers for that attorney's."""
    home = _home(tmp_path, LEE, _docx(_p("Ann Roe", line, "ann@firm.example")))
    assert _look(home, _docx(_p("Lee Park", line))) == ([], [])


@pytest.mark.parametrize(
    ("example", "said"),
    [
        (_p("Ann Roe  Direct: 555-010-7777"), True),
        (_p("Ann Roe") + _p("Attorney at Law") + _p("Direct: 555-010-7777"), True),
        (_p("Ann Roe", "555-010-7777"), True),
        (_p("555-010-7777") + _p("SBN 700001"), True),
        (_p("Harbor Clinic, 555-010-7777"), False),
        (
            _p("Harbor Clinic, 555-010-7777") + _p("") + _p("The bill is enclosed.") + _p("Truly,") + _p("Ann Roe"),
            False,
        ),
        (_p("The clinic's billing office may be reached by anyone at 555-010-7777") + _p("Ann Roe"), False),
        (_p("Ann Roe") + _p("Lee Park") + _p("555-010-7777"), False),  # a letterhead's own number
    ],
)
def test_a_value_the_roster_lacks_is_said_only_where_the_example_has_it_by_one_other_attorneys_details(
    tmp_path: Path, example: str, said: bool
) -> None:
    """The letter's own signer stands beside it now, so the example is where it is seen whose it was."""
    found, lines = _look(_home(tmp_path, LEE, _docx(example)), _docx(_p("Lee Park") + _p("(555) 010-7777")))
    assert found == ([(MINE, "Ann Roe", ["phone number"], ["body 2"])] if said else [])
    assert len(lines) == said


def test_everything_of_one_attorneys_is_one_line_and_names_alone_are_one_line_for_them_all(tmp_path: Path) -> None:
    example = _docx(_p("Ann Roe", "SBN 700001") + _p("AR:kt"))
    made = _docx(_p("Lee Park") + _p("SBN 700001") + _p("AR:kt"), header=_p("Ann Roe") + _p("Kit Moss") + _p("Jo Vale"))
    more = json.loads(ROSTER)
    more["attorneys"] += [
        {"name": n, "emails": [f"{n[:3].strip().lower()}@firm.example"]} for n in ("Kit Moss", "Jo Vale")
    ]
    home = _home(tmp_path, LEE, example, json.dumps(more).encode())
    _found, lines = _look(home, made)
    assert lines == [
        "ATTORNEY in Letter.docx: Ann Roe: name, bar number, initials; signs: Lee Park; body 2, 3, header 1",
        "ATTORNEY in Letter.docx: full name only: Kit Moss (header 2), Jo Vale (header 3); signs: Lee Park",
    ]
    # Without the example, initials are looked for nowhere.
    (home / "library" / "demand" / "examples" / "one.docx").unlink()
    assert "name, bar number; signs" in _look(home, made)[1][0]


DIRECT = [
    (_p("Please call me directly at (555) 010-7000."), "", "body 1"),
    (_p("Please call me at (555) 010-7000 with any questions."), "", "body 1"),
    (_p("Write to my desk: desk7@firm.example."), "", "body 1"),
    ("", _p("Direct: (555) 010-7000"), "header 1"),
    ("", _p("(555) 010-7000"), "header 1"),
    ("", _p("Ann Roe") + _p("Lee Park") + _p("Direct: (555) 010-7000"), "header 3"),
]  # fmt: skip


@pytest.mark.parametrize(("body", "header", "at"), DIRECT)
def test_a_direct_number_away_from_any_attorneys_details_is_said_unless_the_signer_signed_the_example(
    tmp_path: Path, body: str, header: str, at: str
) -> None:
    """FALSIFIER: ask for an attorney's name beside it, and another attorney's direct number passes unsaid."""

    def letter(who: str) -> bytes:
        closing = _p("The bill is enclosed, as are the records the clinic sent.") + _p("Very truly yours,")
        return _docx(body + closing + _p(who) + _p("cc: Kit Moss"), header=header)

    folder = _home(tmp_path, LEE, letter("Ann Roe")) / "library" / "demand" / "examples"
    home = tmp_path / "row"
    what = "email address" if "@" in body else "phone number"
    (line,) = [x for x in _look(home, letter("Lee Park"))[1] if "full name only" not in x]
    assert line == f"ATTORNEY in Letter.docx: {what} {attorney_marks.UNKNOWN}; signs: Lee Park; {at}"
    # Their own example, by who signed it, and by what the library holds as theirs; and what two attorneys' letters have.
    for examples, tier in (([letter("Lee Park")], ""), ([letter("The firm")], "attorney"),
                           ([letter("Ann Roe"), letter("Lee Park")], "")):  # fmt: skip
        for old in folder.glob("*.docx"):
            old.unlink()
        for i, data in enumerate(examples):
            (folder / f"{i}.docx").write_bytes(data)
        (folder / CHOICE).write_text(json.dumps({"attorney": LEE, "examples": [{"name": "0.docx", "tier": tier}]}))
        assert not [x for x in _look(home, letter("Lee Park"))[1] if "full name only" not in x]


@pytest.mark.parametrize("who", [LEE, None])
def test_a_direct_number_is_said_when_the_examples_signer_or_the_letters_is_not_known(
    tmp_path: Path, who: dict[str, Any] | None
) -> None:
    home = _home(tmp_path, who, _docx(_p("Please call me at (555) 010-7000.") + _p("The firm")))
    blank = home / "library" / "demand" / "base"
    blank.mkdir()
    (blank / "form.docx").write_bytes(
        _docx(_p("Please call me at (555) 010-7000.") + _p("Yours,") + _p("The firm") + _p("Ann Roe"))
    )
    assert attorney_marks.UNKNOWN in _look(home, _docx(_p("Please call me at (555) 010-7000.")))[1][-1]


@pytest.mark.parametrize(
    "line",
    [
        "For the records, call the clinic at (555) 010-7000.",
        "Please call me with questions. The clinic is at (555) 010-7000.",
        "Please call me at (555) 010-4000.",  # the firm's own
    ],
)
def test_a_clinics_number_in_an_ordinary_sentence_and_the_firms_own_are_left_out(tmp_path: Path, line: str) -> None:
    home = _home(tmp_path, LEE, _docx(_p(line) + _p("Very truly yours,") + _p("") + _p("Enclosures") + _p("Ann Roe")))
    assert _look(home, _docx(_p(line) + _p("Lee Park"))) == ([], [])


#: The measured shape (2026-12-16): a firm named for two of its four attorneys, one of them the only one with a caption
#: block, whose phone, fax and email every letter's head prints; two with no bar number; a short first name in the case
#: system and the long one on paper; a middle name; initials with a typist's for two and without for two.
FIRM = json.dumps(
    {
        "schema_version": 1,
        "attorneys": [
            {
                "name": "Nat Vance",
                "emails": ["nat@vanceandorr.example"],
                "bar_number": "700011",
                "caption_block": [
                    "Nathaniel B. Vance, Esq. (SBN 700011)", "Vance & Orr, LLP", "12 Invented Lane", "Nowhere, California 90000",
                    "Telephone: (555) 010-5000", "Facsimile: (555) 010-5001", "Email: nat@vanceandorr.example",
                ],
                "signs": {
                    "demand": {"signer": "Nathaniel B. Vance", "title": "Attorney at Law", "initials": "NBV/jt"},
                    "letters": {"name": "Nathaniel B. Vance", "title": "Attorney at Law", "initials": "NBV"},
                },
            },
            {
                "name": "Ida Orr",
                "emails": ["ida@vanceandorr.example"],
                "bar_number": "700012",
                "signs": {
                    "demand": {"signer": "Ida Maren Orr", "title": "Founding Partner", "initials": "IMO/rs"},
                    "letters": {"name": "Ida M. Orr", "initials": "IMO"},
                },
            },
            {
                "name": "Gus Orr",
                "emails": ["gus@vanceandorr.example"],
                "signs": {"letters": {"name": "Gus T. Orr", "title": "Attorney at Law", "initials": "GTO"}},
            },
            {
                "name": "Una Pell",
                "emails": ["una@vanceandorr.example"],
                "signs": {"letters": {"name": "Una R. Pell", "initials": "URP"}},
            },
        ],
    }
).encode()  # fmt: skip
SIGNS = {
    "Nat Vance": ("Nathaniel B. Vance", "700011", "nat", "NBV/jt"), "Ida Orr": ("Ida Maren Orr", "700012", "ida", "IMO/rs"),
    "Gus Orr": ("Gus T. Orr", "700013", "gus", "GTO/jt"), "Una Pell": ("Una R. Pell", "700014", "una", "URP/rs"),
}  # fmt: skip


def _letter(who: str, listed: bool = False, **kept: str) -> bytes:
    """A letter of that attorney's, the firm's head on it; ``kept``: what stays of another's."""
    name, bar, mail, initials = SIGNS[who]
    head = _p("VANCE & ORR, LLP") + _p("12 Invented Lane, Nowhere, California 90000")
    head += "".join(_p(n) for n, *_ in SIGNS.values()) if listed else ""
    head += _p("Telephone: (555) 010-5000", "Facsimile: (555) 010-5001") + _p("Email: nat@vanceandorr.example")
    body = _p("Harbor Clinic, (555) 010-9999") + _p("Dr. Pell saw the client at the request of Vance & Orr.")
    sign = _p("Very truly yours,") + _p("VANCE & ORR, LLP") + _p(kept.get("name", name)) + _p("Attorney at Law")
    sign += _p(f"SBN {kept.get('bar', bar)}") + _p(f"{mail}@vanceandorr.example | info@vanceandorr.example")
    return _docx(body + sign + _p(kept.get("initials", initials)) + _p("Enclosures"), header=head)


@pytest.mark.parametrize("example", SIGNS)
@pytest.mark.parametrize("who", SIGNS)
def test_each_of_four_signers_correct_letters_say_nothing_and_one_left_detail_stands_alone(
    tmp_path: Path, who: str, example: str
) -> None:
    """Whoever's letter was copied. FALSIFIER: a surname alone, or the caption block's phone, fax and email as that
    attorney's, and every signer but one is told 3 to 5 things that are not wrong."""
    home = _home(tmp_path, {"name": who, "source": "lead"}, _letter(example), FIRM)
    assert _look(home, _letter(who)) == ([], [])
    if example != who:
        _name, bar, _mail, initials = SIGNS[example]
        for kept, what, at in (({"bar": bar}, "bar number", 7), ({"initials": initials}, "initials", 9)):
            assert _look(home, _letter(who, **kept))[1] == [
                f"ATTORNEY in Letter.docx: {example}: {what}; signs: {who}; body {at}"
            ]


@pytest.mark.parametrize("who", SIGNS)
def test_a_letterhead_that_lists_every_attorney_is_one_line_for_each_signer(tmp_path: Path, who: str) -> None:
    home = _home(tmp_path, {"name": who, "source": "lead"}, _letter("Nat Vance", listed=True), FIRM)
    (line,) = _look(home, _letter(who, listed=True))[1]
    assert line.startswith("ATTORNEY in Letter.docx: full name only: ") and line.count("header") == 3


@pytest.mark.parametrize("who", [None, {"hold": "attorney_not_rostered", "name": "Kit Moss"}])
def test_with_no_signer_known_it_says_so_once_and_still_compares(tmp_path: Path, who: dict[str, Any] | None) -> None:
    home = _home(tmp_path, who, _docx(_p("AR:kt")))
    found, lines = _look(home, _docx(_p("Lee Park") + _p("AR:kt")))
    assert found == [(MINE, "Ann Roe", ["initials"], ["body 2"]), (MINE, "Lee Park", ["name"], ["body 1"])]
    assert lines[0].startswith("WHO SIGNS IS NOT SETTLED") and "signs: not settled" in lines[1] and len(lines) == 3


def test_a_firm_whose_attorneys_were_not_read_is_said_and_still_compared(tmp_path: Path) -> None:
    home = _home(tmp_path, LEE, _docx(_p("AR:kt") + _p("555-010-7777")), roster=None)
    found, lines = _look(home, _docx(_p("Ann Roe") + _p("AR:kt") + _p("555-010-7777")))
    assert found == [(LEFT, None, ["initials"], ["body 2"])] and "WERE NOT READ" in lines[0]
    assert lines[1] == f"ATTORNEY in Letter.docx: initials {attorney_marks.UNKNOWN}; signs: Lee Park; body 2"


def test_a_part_that_cannot_be_read_is_said_and_never_taken_for_nobody_named(tmp_path: Path) -> None:
    notes, lines = attorney_marks.look(_home(tmp_path, LEE), {}, [("Letter.docx", _docx(_p("x"), header="<w:p>"))])
    assert [n["code"] for n in notes] == [attorney_marks.UNCHECKED] and len(lines) == 1


def test_a_crash_is_a_note_and_never_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attorney_marks, "_owned", lambda *_a: 1 / 0)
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
    row = {"id": ROW, "matter_id": "m-1", "envelope": {"work_kind": "drafting"}}
    row_tools.check(home, row, tmp_path / "result.json")
    said = [x for x in capsys.readouterr().out.splitlines() if x.startswith("ATTORNEY in")]
    assert len(said) == 1 and f"full name only: {others} (body 2); signs: {signer or 'Ann Roe'}" in said[0]
    kept = (home / result_check.CHECK_JSON).read_text()
    (note,) = [n for n in json.loads(kept)["notes"] if n["code"] == MINE]
    assert note == lead_says.said({"code": MINE, "file": "Letter.docx", "who": others, "what": ["name"],
                                   "at": ["body 2"], "signer": signer or "Ann Roe"})  # fmt: skip
    assert "kettle" not in kept and not [f for f in json.loads(kept)["findings"] if f["code"] == MINE]
