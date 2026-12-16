"""Each named difference between a drafted letter and one finished example (documents/format_named.py). Every name,
date and word is invented; the letters are built here so each test changes one thing about the formatting."""

from __future__ import annotations

import io
import zipfile

import pytest

from packs.law_ca.documents import format_named
from packs.law_ca.documents.format_named import differences
from packs.law_ca.tests import revise_support as docs

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SIZE = "24"
SENTENCE = "The lantern keeper walked the length of the orchard wall before the bell had rung twice in the evening air."
OTHER = "A second invented paragraph says nothing of use and goes on long enough to be counted as a paragraph of text."


def r_pr(*marks: str, size: str = SIZE, font: str = "Garamond") -> str:
    return f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}"/>{"".join(marks)}<w:sz w:val="{size}"/></w:rPr>'


B, U, SLANT = "<w:b/>", '<w:u w:val="single"/>', "<w:i/>"


def line(text: str, *marks: str, p_pr: str = "", **run: str) -> str:
    return docs.para(docs.run(text, r_pr(*marks, **run)), p_pr=f"<w:pPr>{p_pr}</w:pPr>")


BLANK = line("")
LEFT, CENTER, RIGHT = "", '<w:jc w:val="center"/>', '<w:jc w:val="right"/>'
AFTER = '<w:spacing w:after="240"/>'


def a_cell(text: str, p_pr: str = LEFT, size: str = "22", fill: str = "", marks: tuple[str, ...] = ()) -> str:
    shade = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
    return f"<w:tc><w:tcPr>{shade}</w:tcPr>{line(text, *marks, p_pr=p_pr, size=size)}</w:tc>"


GRID = "".join(f'<w:{s} w:val="single" w:sz="4"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))


def a_table(*rows: list[str], borders: str = GRID, row_pr: str = "") -> str:
    made = "".join(f"<w:tr><w:trPr>{row_pr}</w:trPr>{''.join(r)}</w:tr>" for r in rows)
    return f"<w:tbl><w:tblPr><w:tblBorders>{borders}</w:tblBorders></w:tblPr>{made}</w:tbl>"


CHARGES = a_table(
    [a_cell("Keeper", fill="D9D9D9", marks=(B,)), a_cell("Lamps", fill="D9D9D9", marks=(B,))],
    [a_cell("Orla Fenwick"), a_cell("14", RIGHT)],
    [a_cell("Tamsin Reeve"), a_cell("9", RIGHT)],
)
MAIL = line("VIA COURIER ONLY", B, U) + BLANK
REGARDING = line("RE: Fenwick v. Reeve", B) + line("Lamp Number: 20417", B)
TYPIST = BLANK + line("OF/tr")
SIGNING = line("Yours in good order,") + BLANK + BLANK + line("Orla Fenwick") + line("Keeper of Lamps")


def letter(
    *,
    mail: str = MAIL,
    address: int = 3,
    regarding: str = REGARDING,
    body: str | None = None,
    table: str = CHARGES,
    signing: str = SIGNING,
    typist: str = TYPIST,
) -> str:
    opening = line("March 3, 2031") + BLANK + mail
    opening += "".join(line(f"Invented address line {'abcd'[n]}") for n in range(address)) + BLANK
    opening += regarding + BLANK + line("Dear Keeper:") + BLANK
    text = (
        line(SENTENCE) + BLANK + line("THE WALL", B, U) + BLANK + line(OTHER) + BLANK + table + BLANK + line(SENTENCE)
    )
    return opening + (text if body is None else body) + BLANK + signing + typist


def made(body: str, *, sect: str = "", parts: dict[str, str] | None = None) -> bytes:
    """``body`` as a Word file, with its own section properties, headers and their relationships when given."""
    data = docs.docx(body)
    if not sect:
        return data
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            raw = src.read(name)
            dst.writestr(name, raw.replace(docs.SECT.encode(), sect.encode()) if name == "word/document.xml" else raw)
        rels = "".join(f'<Relationship Id="{i}" Type="{R}/header" Target="{i}.xml"/>' for i in parts or {})
        dst.writestr(
            "word/_rels/document.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>',
        )
        for i, xml in (parts or {}).items():
            dst.writestr(f"word/{i}.xml", f"<w:hdr {docs.NS}>{xml}</w:hdr>")
    return out.getvalue()


REFERENCE = made(letter())


def off(**change: object) -> list[str]:
    return differences(made(letter(**change)), REFERENCE)  # type: ignore[arg-type]


def test_a_letter_formatted_like_its_example_differs_in_nothing() -> None:
    """Other words, another count of address lines, another matter: the format is what is compared."""
    body = line(OTHER) + BLANK + line("WHAT THE BELL DID", B, U) + BLANK + line(SENTENCE + " " + OTHER)
    body += BLANK + CHARGES.replace("Orla Fenwick", "Someone Else Entirely") + BLANK + line(OTHER)
    assert off() == []
    assert off(body=body, address=4) == []


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"mail": ""}, ["opening block, group 2 of the example's 5 (1 line, bold, underline, capitals, left) is missing here"]),
        ({"typist": ""}, ["closing block, group 3 of the example's 3 (1 line, initials divided by a slash, plain, left) is "
                          "missing here"]),
        ({"regarding": line("RE: Fenwick v. Reeve", B, U) + line("Lamp Number: 20417", B)},
         ["opening block, group 4 of 5, underline: in part here; on no line in the example"]),
        ({"signing": line("Yours in good order,", p_pr='<w:spacing w:after="480"/>') + line("Orla Fenwick")
          + line("Keeper of Lamps", p_pr=AFTER), "typist": line("OF/tr")},
         ["closing block spacing: paragraph spacing here; blank lines in the example"]),
        ({"table": CHARGES.replace('<w:sz w:val="22"/>', '<w:sz w:val="24"/>')},
         ["table 1 header row size: 12 pt here; 11 pt in the example", "table 1 rows size: 12 pt here; 11 pt in the example"]),
        ({"table": CHARGES.replace("<w:pPr></w:pPr>", f"<w:pPr>{CENTER}</w:pPr>", 1)},
         ["table 1 header row, column 1 alignment: centered here; left in the example"]),
        ({"table": CHARGES.replace('<w:insideV w:val="single" w:sz="4"/>', "")},
         ["table 1 lines down: some here; all in the example"]),
        ({"table": CHARGES.replace("D9D9D9", "auto")}, ["table 1 header row shading: none here; D9D9D9 in the example"]),
    ],
)  # fmt: skip
def test_each_kind_of_difference_is_named_by_its_place_and_property(change: dict[str, str], said: list[str]) -> None:
    assert off(**change) == said


def test_the_body_text_and_headings_are_named() -> None:
    justified = line(SENTENCE, p_pr='<w:spacing w:line="480" w:lineRule="auto"/><w:jc w:val="both"/>', size="22")
    text = justified + BLANK + line("THE WALL", B, p_pr=CENTER) + justified + BLANK + CHARGES + BLANK + justified
    assert off(body=text) == [
        "body text size: 11 pt here; 12 pt in the example",
        "body text line spacing: 2 here; 1 in the example",
        "body text alignment: justified here; left in the example",
        "headings: 1 of 1 bold, capitals, centered here; bold, underline, capitals, left in the example",
        "space below a heading: no space here; 1 blank line in the example",
    ]


MARGINS = '<w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="{r}" w:bottom="1440" w:left="1440"/>'
FIRST = f'<w:headerReference xmlns:r="{R}" w:type="first" r:id="rOne"/>'
REST = f'<w:headerReference xmlns:r="{R}" w:type="default" r:id="rTwo"/>'
PAGED = '<w:p><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r></w:p>'


def test_the_page_and_a_missing_first_page_header_are_named() -> None:
    held = {"rOne": line("An invented letterhead"), "rTwo": PAGED}
    example = made(letter(), sect=f"<w:sectPr>{FIRST}{REST}{MARGINS.format(r=1440)}<w:titlePg/></w:sectPr>", parts=held)
    assert differences(example, example) == []
    draft = made(letter(), sect=f"<w:sectPr>{REST}{MARGINS.format(r=1800)}<w:titlePg/></w:sectPr>", parts=held)
    assert differences(draft, example) == [
        "right margin: 1.25 inches here; 1 inches in the example",
        "first page header: nothing here; words or a picture in the example",
    ]


def test_variations_the_check_was_not_built_from_are_named() -> None:
    """Law 19, Unseen: faults no rehearsed letter had. A signature block moved to the right by tabs, an italic
    heading's emphasis lost, a font that comes from a style, an extra table column, an email line gone."""
    tabbed = "".join(docs.para(f"<w:r>{r_pr()}<w:tab/><w:tab/><w:tab/><w:tab/><w:t>{t}</w:t></w:r>", p_pr="<w:pPr/>")
                     for t in ("Orla Fenwick", "Keeper of Lamps"))  # fmt: skip
    assert off(signing=line("Yours in good order,") + BLANK + BLANK + tabbed) == [
        "closing block, group 2 of 3, indent: 2 inches here; 0 inches in the example"
    ]
    wide = a_table(
        [a_cell(t, fill="D9D9D9", marks=(B,)) for t in "abc"], [a_cell("x"), a_cell("1", RIGHT), a_cell("2", RIGHT)]
    )
    assert off(table=wide) == ["table 1 columns: 3 here; 2 in the example"]
    with_email = made(letter(mail=line("keeper@lamps.example", SLANT) + BLANK))
    assert differences(made(letter(mail="")), with_email) == [
        "opening block, group 2 of the example's 5 (1 line, an email address, italic, left) is missing here"
    ]
    styled = REFERENCE  # the same words in a font no run names: the paragraph style's
    plain = made(letter().replace('<w:rFonts w:ascii="Garamond" w:hAnsi="Garamond"/>', ""))
    named = {d.split(":")[0] for d in differences(plain, styled)}
    assert {"body text font", "heading font", "opening block font", "closing block font", "table 1 rows font"} <= named


def test_no_word_of_either_document_is_said() -> None:
    draft = made(
        letter(mail="", typist="", table=CHARGES.replace('"22"', '"26"'), signing=line("Cordially, I remain,", SLANT))
    )
    said = " ".join(differences(draft, REFERENCE)).lower()
    assert said
    for word in ("courier", "fenwick", "keeper", "reeve", "20417", "cordially", "wall", "of/tr", "lamps"):
        assert word not in said


def test_a_file_code_cannot_read_gives_no_difference_and_the_command_says_so(tmp_path, capsys) -> None:
    assert differences(b"not a word file", REFERENCE) == []
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    a.write_bytes(made(letter(typist="")))
    b.write_bytes(REFERENCE)
    assert format_named.main([str(a), str(b)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "DIFFERENCES 1"
    a.write_bytes(b"not a word file")
    assert format_named.main([str(a), str(b)]) == 2


def test_a_new_version_is_charged_by_what_is_measured_not_by_the_sentence() -> None:
    """A group added above the one the live version already had wrong moves its number in the sentence. FALSIFIER:
    compare the sentences, and the new version is refused for the firm's own file."""
    wrong = line("RE: Fenwick v. Reeve", B, U) + line("Lamp Number: 20417", B)
    moved = line("An extra invented line", SLANT) + BLANK + MAIL
    theirs, live, new = (format_named.measure(made(x)) for x in (
        letter(), letter(regarding=wrong), letter(regarding=wrong, mail=moved)))  # fmt: skip
    assert theirs is not None and live is not None and new is not None
    was, now = format_named.compared(live, theirs), format_named.compared(new, theirs)
    assert was == ["opening block, group 4 of 5, underline: in part here; on no line in the example"]
    assert now == ["opening block, group 5 of 6, underline: in part here; on no line in the example"]
    assert format_named.added(now, was) == []
    # Unseen: a table put above a table the live version already had wrong, itself like the example's; and one that
    # is wrong in the same way, which the live version had once.
    plain = CHARGES.replace("D9D9D9", "auto")
    live, above, twice = (format_named.measure(made(letter(table=t))) for t in (
        plain, CHARGES + BLANK + plain, plain + BLANK + plain))  # fmt: skip
    assert live is not None and above is not None and twice is not None
    was = format_named.compared(live, theirs)
    assert len(was) == 1 and format_named.added(format_named.compared(above, theirs), was) == []
    assert format_named.added(format_named.compared(twice, theirs), was) == [
        "table 2 header row shading: none here; D9D9D9 in the example"
    ]
