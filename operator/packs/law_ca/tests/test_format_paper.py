"""The page itself: a court paper's line numbers, footer, caption and signature block against a finished example's
(documents/format_frame.py, format_caption.py, format_page_one.py). Every paper is invented (paper_support.py)."""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.documents import format_measure, format_named
from packs.law_ca.documents.format_named import differences
from packs.law_ca.documents.format_page_one import PageOne
from packs.law_ca.documents.format_page_one import differences as on_page_one
from packs.law_ca.tests import paper_support as s

EXAMPLE = s.paper()
BOTTOM, MIDDLE = s.LINE.format("bottom", 8), s.LINE.format("right", 8)
BARE = [x for x in s.parties() if x]
PLACE = "ending {} inches from the page's edge and {} from the text"


def test_the_delivered_papers_faults_are_each_named_once_first_seen_first() -> None:
    """The faults an attorney found by looking, in a paper in which nothing was named."""
    draft = s.paper(
        left=2160,
        header="",
        own=s.OWN,
        footer=s.NUMBERED,
        case=s.caption(p_pr=s.EXACT.format(200), left=BOTTOM, names=BARE),
        sign=s.PLAIN_SIGNING,
    )
    assert differences(draft, EXAMPLE) == [
        "left margin: 1.5 inches here; 1 inches in the example",
        f"line numbers: Word's own line numbering, from 1, {PLACE.format('1.25', '0.25')} here; "
        f"a column of numbers in the header, 1 to 28, {PLACE.format('0.85', '0.15')} in the example",
        "footer: a page number here; a page number, then a line across, then a title line in the example",
        "caption lines: under it here; under it and down its middle in the example",
        "caption line spacing: 10 pt here; 12 pt in the example",
        "space between the caption's groups of lines: 0 pt here; 12 pt in the example",
        "signature block: none set apart (no table, no line to sign on, nothing on the right) here; "
        "a table of 2 columns, a line to sign on, on the right in the example",
    ]


@pytest.mark.parametrize(
    ("draft", "said"),
    [
        (s.paper(header=s.drawn(s.column(), left=-0.95)),
         [f"line numbers' place: {PLACE.format('0.45', '0.55')} here; {PLACE.format('0.85', '0.15')} in the example"]),
        (s.paper(header=s.drawn(s.column(last=25))), ["line numbers: 1 to 25 here; 1 to 28 in the example"]),
        (s.paper(header=s.drawn(s.column(pitch=440))),
         ["line numbers' spacing: 22 pt apart here; 24 pt in the example"]),
        (s.paper(header=""), ["line numbers: none here; a column of numbers in the header, 1 to 28, "
                              f"{PLACE.format('0.85', '0.15')} in the example"]),
        (s.paper(footer=s.TITLED.replace(s.RULED, "")),
         ["footer: a page number, then a title line here; a page number, then a line across, then a title line in the "
          "example"]),
        (s.paper(case=s.caption(widths=(3600, 5760))), ["caption column widths: 2.50, 4.00 inches here; 3.25, 3.25 "
                                                        "inches in the example"]),
        (s.paper(case=s.caption(right=BOTTOM)),
         ["the line under the caption: from the left margin to the right margin here; from the left margin to 3.25 "
          "inches in the example"]),
        (s.paper(case=s.caption(left=s.LINE.format("bottom", 18) + s.LINE.format("right", 18))),
         ["caption lines' thickness: 2.25 pt here; 1 pt in the example"]),
        (s.paper(case=s.caption(margins='<w:tcMar><w:left w:w="0" w:type="dxa"/></w:tcMar>')),
         ["caption cell margins (top, bottom, left, right): 0.00, 0.00, 0.00, 0.07 inches here; 0.00, 0.00, 0.07, 0.07 "
          "inches in the example"]),
        (s.paper(case=s.caption(row='<w:trHeight w:val="1500" w:hRule="exact"/>')),
         ["caption row height: held to an exact height here; free to grow in the example"]),
        (s.paper(case=s.caption(row='<w:trHeight w:val="5000"/>')),
         ["caption row height: at least 3.47 inches here; not set in the example"]),
        (s.paper(case=s.caption(names=[x.capitalize() for x in s.parties()])),
         ["caption, column 1, lines that begin in capitals: none here; some in the example"]),
        (s.paper(head=s.opening(above=5)),
         ["opening block, space above group 2 of 3 (2 lines, bold, capitals, centered): 60 pt here; 24 pt in the "
          "example"]),
        (s.paper(head=s.opening(below=3)),
         ["opening block, space above group 3 of 3 (a table): 36 pt here; 12 pt in the example"]),
        (s.paper(case=s.tabbed()), ["caption: text set with tabs here; a table in the example"]),
        (s.paper(sign=s.signing(line=False)),
         ["signature block: a table of 2 columns, no line to sign on, on the right here; a table of 2 columns, a line "
          "to sign on, on the right in the example"]),
        (s.paper(sign=s.signing(right=False)),
         ["signature block: a table of 2 columns, a line to sign on, on the left here; a table of 2 columns, a line to "
          "sign on, on the right in the example"]),
    ],
)  # fmt: skip
def test_each_part_of_the_page_is_named_by_its_place_and_measure(draft: bytes, said: list[str]) -> None:
    assert differences(draft, EXAMPLE) == said


def test_a_caption_set_with_tabs_is_measured_too() -> None:
    """Unseen: no rehearsed paper had one. Its line is typed, and its right side begins at a tab stop."""
    example = s.paper(case=s.tabbed())
    assert differences(example, example) == []
    assert differences(s.paper(case=s.tabbed(many=12)), example) == []  # names of fifteen words are no body text
    assert differences(s.paper(case=s.tabbed(under=20)), example) == [
        "the line under the caption: from the left margin to 1.67 inches here; from the left margin to 3.17 inches in "
        "the example"
    ]
    assert differences(s.paper(case=s.tabbed(stop=4000)), example) == [
        "caption, where its right side begins: 2.78 inches here; 3.25 inches in the example"
    ]
    bordered = s.tabbed(under=0) + s.p(
        "", '<w:pBdr><w:bottom w:val="single" w:sz="6"/></w:pBdr><w:ind w:right="4800"/>'
    )
    assert differences(s.paper(case=bordered), example) == []  # the same line, drawn as a border


def _header(*numbers: str) -> bytes:
    return s.paper(header="".join(numbers))


@pytest.mark.parametrize(
    "same",
    [
        s.paper(case=s.caption(12)),
        s.paper(head=s.opening(attorney=7, above=1)),  # the court's name held to its line
        s.paper(head=s.opening(attorney=7)),
        _header(s.vml(s.column())),
        _header(s.vml(s.column(), left=0.45, relative="page")),
        _header(s.drawn(s.column(), left=0.45, relative="page")),
        _header(s.column().replace("<w:pPr>", '<w:pPr><w:framePr w:w="576" w:hAnchor="page" w:x="648"/>')),
        s.paper(case=s.caption(left="").replace(
            "<w:tblPr>", f"<w:tblPr><w:tblBorders>{BOTTOM}{s.LINE.format('insideV', 8)}</w:tblBorders>"
        ).replace('w:type="dxa"/></w:tcPr>', f'w:type="dxa"/><w:tcBorders>{s.LINE.format("bottom", 8)}</w:tcBorders></w:tcPr>', 1)
         .replace('<w:tcW w:w="4680" w:type="dxa"/></w:tcPr>', '<w:tcW w:w="4680" w:type="dxa"/><w:tcBorders><w:bottom w:val="nil"/></w:tcBorders></w:tcPr>')),
        s.paper(case=s.caption(widths=(4676, 4684))),
        s.paper(footer=s.TITLED.replace("REQUESTS FOR LAMPS", "FOURTH AND LAST REQUESTS FOR LAMPS OF THE WALL")),
    ],
    ids=["twelve parties", "court's name on its line", "one more line above", "VML", "VML from the page",
         "drawn from the page", "a paragraph frame", "the table's own lines", "rounding", "a longer title"],
)  # fmt: skip
def test_the_same_page_made_another_way_or_for_other_parties_shows_nothing(same: bytes) -> None:
    assert differences(same, EXAMPLE) == [] and differences(EXAMPLE, same) == []


def test_a_signature_table_is_the_same_one_whatever_follows_it() -> None:
    """A second signature after a proof of service makes the first no part of the closing block."""
    assert differences(s.paper(more=s.p(s.BODY) + s.PLAIN_SIGNING), EXAMPLE) == []


def test_a_file_that_names_no_page_size_is_read_on_word_s_own() -> None:
    bare = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(EXAMPLE)) as src, zipfile.ZipFile(bare, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, src.read(name).replace(b'<w:pgSz w:w="12240" w:h="15840"/>', b""))
    assert differences(bare.getvalue(), EXAMPLE) == [] == differences(EXAMPLE, bare.getvalue())
    assert differences(s.paper(sign=s.PLAIN_SIGNING), bare.getvalue())[0].startswith("signature block: none set apart")


def test_line_numbers_a_list_gives_are_read_though_the_box_holds_no_figure() -> None:
    """Unseen: 28 empty paragraphs numbered by Word's list."""
    item = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' + s.DOUBLE + '<w:jc w:val="right"/>'
    level = '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1"/></w:lvl>'
    held = f'<w:abstractNum w:abstractNumId="0">{level}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    out = io.BytesIO(_header(s.drawn(s.p("", item) * 28)))
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("word/numbering.xml", f"<w:numbering {s.NS}>{held}</w:numbering>")
    assert differences(out.getvalue(), EXAMPLE) == []


def test_page_ones_own_header_and_footer_are_read_apart_and_a_shared_difference_is_said_once() -> None:
    example = s.paper(first=(s.drawn(s.column()), s.TITLED))
    assert differences(EXAMPLE, example) == []  # the same on every page, however the file says it
    assert differences(s.paper(footer=s.NUMBERED, first=(s.drawn(s.column()), s.NUMBERED)), example) == [
        "footer: a page number here; a page number, then a line across, then a title line in the example"
    ]
    assert differences(s.paper(first=("", s.TITLED)), example) == [
        "line numbers on page 1: none here; numbered in the example"
    ]


def test_a_wrong_margin_is_one_line_though_the_caption_and_the_numbers_move_with_it() -> None:
    draft = s.paper(left=2160, case=s.caption(widths=(4320, 4320)))
    assert differences(draft, EXAMPLE) == ["left margin: 1.5 inches here; 1 inches in the example"]


def test_where_the_numbers_stand_is_not_guessed() -> None:
    grouped = s.vml(s.column()).replace("<v:shape ", '<v:group style="width:9pt"><v:shape ')
    grouped = grouped.replace("</v:shape>", "</v:shape></v:group>")
    made, theirs = (format_measure.measure(x) for x in (_header(grouped), EXAMPLE))
    assert made is not None and theirs is not None
    assert format_named.told(made, theirs) == ([], ["where the line numbers stand"])


def test_no_word_of_either_paper_is_said() -> None:
    said = " ".join(differences(s.paper(case=s.tabbed(), sign=s.PLAIN_SIGNING, footer=s.NUMBERED), EXAMPLE)).lower()
    assert said
    for word in ("fenwick", "keeper", "lamp", "0417", "county", "counsel", "reeve", "plaintiff"):
        assert word not in said


@pytest.mark.parametrize(
    ("mine", "theirs", "said"),
    [
        ({"body": True}, {"broken": True}, ["page 1: body text starts on it here; after it in the example"]),
        ({"body": True}, {"room": 40.0}, []),  # the example's caption filled its page: nothing kept the text off
        ({"room": 40.0}, {"body": True}, []),  # more parties than the example's: the caption filled this one
        ({"room": 300.0}, {"body": True}, ["page 1: body text starts after it, with room left, here; on it in the example"]),
        ({"end": 260.0}, {}, ["page 1, where the caption ends: 3.6 inches down here; 5.0 inches down in the example"]),
        ({"end": 560.0, "lines": 44}, {}, []),  # longer by its parties
        ({"end": 260.0, "lines": 11}, {}, []),  # shorter by them
        ({"end": None}, {}, []),
    ],
)  # fmt: skip
def test_page_one_is_judged_by_what_is_fixed_never_by_the_captions_length(mine, theirs, said) -> None:
    whole = {"body": False, "broken": False, "room": 200.0, "top": 200.0, "end": 360.0, "lines": 20}
    made, example = PageOne(**{**whole, **mine}), PageOne(**{**whole, **theirs})
    assert on_page_one(made, example, named=False) == said
    assert not any("caption" in x for x in on_page_one(made, example, named=True))


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_a_paper_saved_again_by_another_program_shows_nothing(tmp_path: Path) -> None:
    papers = {
        "table": EXAMPLE,
        "tabs": s.paper(case=s.tabbed(), header=s.vml(s.column())),
        "own": s.paper(header="", own=s.OWN, first=("", s.NUMBERED)),
    }
    for name, data in papers.items():
        (tmp_path / f"{name}.docx").write_bytes(data)
    cmd = ["soffice", f"-env:UserInstallation=file://{tmp_path}/profile", "--headless", "--convert-to", "docx",
           "--outdir", str(tmp_path / "again"), *(str(tmp_path / f"{n}.docx") for n in papers)]  # fmt: skip
    subprocess.run(cmd, check=True, capture_output=True, timeout=180)  # noqa: S603 - soffice, fixed flags and this test's own files; no shell
    for name, data in papers.items():
        again = (tmp_path / "again" / f"{name}.docx").read_bytes()
        assert again != data and differences(again, data) == [] == differences(data, again), name
