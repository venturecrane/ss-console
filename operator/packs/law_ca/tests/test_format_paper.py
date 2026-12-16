"""What stands round the text of a court paper, its line numbers, header and footer, against a finished example's
(documents/format_frame.py). Every paper is invented (paper_support.py)."""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.documents.format_named import differences
from packs.law_ca.tests import paper_support as s

EXAMPLE = s.paper()
PLACE = "ending {} inches from the page's edge and {} from the text"
FOOT = "a page number, then a line across, then a line of text"


def test_the_delivered_papers_margin_numbers_and_footer_are_each_named_once() -> None:
    assert differences(s.paper(left=2160, header="", own=s.OWN, footer=s.NUMBERED), EXAMPLE) == [
        "left margin: 1.5 inches here; 1 inches in the example",
        f"line numbers: Word's own line numbering, from 1, {PLACE.format('1.25', '0.25')} here; "
        f"a column of numbers in the header, 1 to 28, {PLACE.format('0.85', '0.15')} in the example",
        f"footer: a page number here; {FOOT} in the example",
    ]


@pytest.mark.parametrize(
    ("draft", "said"),
    [
        (s.paper(header=s.drawn(s.column(), left=-0.95)),
         f"line numbers' place: {PLACE.format('0.45', '0.55')} here; {PLACE.format('0.85', '0.15')} in the example"),
        (s.paper(header=s.drawn(s.column(), top=-0.25)),
         "line numbers' start: 0.75 inches below the page's edge here; 1.00 inches below the page's edge in the example"),
        (s.paper(header=s.drawn(s.column(last=25))), "line numbers: 1 to 25 here; 1 to 28 in the example"),
        (s.paper(header=s.drawn(s.column(pitch=440))), "line numbers' spacing: 22 pt apart here; 24 pt in the example"),
        (s.paper(header=""), "line numbers: none here; a column of numbers in the header, 1 to 28, "
                             f"{PLACE.format('0.85', '0.15')} in the example"),
        (s.paper(footer=s.TITLED.replace(s.RULED, "")),
         f"footer: a page number, then a line of text here; {FOOT} in the example"),
        (s.paper(left=2160), "left margin: 1.5 inches here; 1 inches in the example"),  # the numbers move with it
    ],
)  # fmt: skip
def test_each_is_named_by_its_place_and_measure_and_one_cause_is_one_line(draft: bytes, said: str) -> None:
    assert differences(draft, EXAMPLE) == [said]


@pytest.mark.parametrize(
    "same",
    [
        s.paper(many=12),
        s.paper(header=s.vml(s.column())),
        s.paper(header=s.vml(s.column(), left=0.45, relative="page")),
        s.paper(header=s.drawn(s.column(), left=0.45, relative="page")),
        s.paper(header=s.column().replace("<w:pPr>", '<w:pPr><w:framePr w:w="576" w:hAnchor="page" w:x="648"/>')),
        s.paper(footer=s.TITLED.replace("ORLA FENWICK'S REQUESTS FOR LAMPS", "COMPLAINT")),
        s.paper(first=(s.drawn(s.column()), s.TITLED)),
    ],
    ids=["twelve parties", "VML", "VML from the page", "drawn from the page", "a paragraph frame", "a title of one word",
         "page 1's own, the same"],
)  # fmt: skip
def test_the_same_page_made_another_way_shows_nothing(same: bytes) -> None:
    assert differences(same, EXAMPLE) == [] and differences(EXAMPLE, same) == []


def _beside(text: str) -> str:
    return s.NUMBERED.replace(f"<w:pPr>{s.CENTER}</w:pPr>", f"<w:r><w:t>{text}</w:t></w:r><w:r><w:tab/></w:r>")


def test_text_beside_the_page_number_is_text_however_many_words_it_has() -> None:
    """FALSIFIER: count its words, and a title of one word is a page number alone."""
    example = s.paper(footer=_beside("COMPLAINT"))
    assert differences(s.paper(footer=_beside("ORLA FENWICK'S FOURTH REQUESTS FOR LAMPS")), example) == []
    assert differences(s.paper(footer=s.NUMBERED), example)[0] == (
        "footer: a page number here; a page number with text beside it in the example"
    )


def test_page_ones_own_header_and_footer_are_read_apart() -> None:
    example = s.paper(first=(s.drawn(s.column()), s.TITLED))
    assert differences(s.paper(footer=s.NUMBERED, first=(s.drawn(s.column()), s.NUMBERED)), example) == [
        f"footer: a page number here; {FOOT} in the example"
    ]
    assert differences(s.paper(first=("", s.TITLED)), example) == [
        "line numbers on page 1: none here; numbered in the example"
    ]


def test_line_numbers_a_list_gives_are_read_though_the_box_holds_no_figure() -> None:
    """Unseen: 28 empty paragraphs numbered by Word's list."""
    item = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' + s.DOUBLE + '<w:jc w:val="right"/>'
    level = '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1"/></w:lvl>'
    held = f'<w:abstractNum w:abstractNumId="0">{level}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    out = io.BytesIO(s.paper(header=s.drawn(s.p("", item) * 28)))
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("word/numbering.xml", f"<w:numbering {s.NS}>{held}</w:numbering>")
    assert differences(out.getvalue(), EXAMPLE) == []


def test_a_place_the_file_does_not_say_is_not_guessed() -> None:
    grouped = s.vml(s.column()).replace("<v:shape ", '<v:group style="width:9pt"><v:shape ')
    grouped = grouped.replace("</v:shape>", "</v:shape></v:group>")
    assert differences(s.paper(header=grouped), EXAMPLE) == []


def test_no_word_of_either_paper_is_said() -> None:
    said = " ".join(differences(s.paper(footer=s.NUMBERED, header=""), EXAMPLE)).lower()
    assert said
    for word in ("fenwick", "keeper", "lamp", "0417", "counsel", "reeve", "plaintiff"):
        assert word not in said


@pytest.mark.skipif(not shutil.which("soffice"), reason="no LibreOffice on this machine")
def test_a_paper_saved_again_by_another_program_shows_nothing(tmp_path: Path) -> None:
    papers = {
        "drawn": EXAMPLE,
        "vml": s.paper(header=s.vml(s.column())),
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
