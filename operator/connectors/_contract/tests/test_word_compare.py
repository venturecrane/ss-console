"""One Word file beside another, and the money printed in one. Every value is invented."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pytest

from records_contract import money
from records_contract.word_compare import compared, made_from, text_of

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def paper(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
    return out.getvalue()


def test_a_corrected_paragraph_is_told_from_one_put_in_its_place() -> None:
    was = [f"Visit {n}: Wren Clinic, room {n * 7}, follow-up" for n in range(1, 9)]
    now = [*was]
    now[2], now[5] = was[2].replace("follow-up", "discharged"), "Plover Imaging took three films of the wrist"
    got = compared(paper(*was), paper(*now))
    assert [(a.n, b.n) for a, b in got.changed] == [(3, 3)] and [(a.n, b.n) for a, b in got.replaced] == [(6, 6)]
    assert (got.kept, got.new, [p.n for p in got.gone]) == (6, 1, [6])


@pytest.mark.parametrize("other", [paper(), b"%PDF-1.7", b""])
def test_a_file_with_no_paragraphs_was_made_from_nothing(other: bytes) -> None:
    assert not compared(other, paper("One.")).made_from and not compared(paper("One."), other).made_from


def test_a_file_with_every_paragraph_corrected_was_still_made_from_the_other_and_the_count_says_so() -> None:
    """FALSIFIER: count only the paragraphs kept as they were, and the one changed most is compared with nothing."""
    was = [f"Visit {n}: Wren Clinic, room {n * 7}, follow-up" for n in range(1, 9)]
    got = compared(paper(*was), paper(*(p.replace("follow-up", "discharged") for p in was)))
    assert got.kept == 0 and got.made_from and got.listed()[0] == "8 of its 8 paragraphs were changed"
    same = compared(paper(*was), paper(*was)).listed()
    assert same == ["0 of its 8 paragraphs were changed", "nothing changed"]
    assert compared(b"%PDF-1.7", b"").listed() == []


def test_of_several_files_the_one_most_of_it_came_from_is_first(tmp_path: Path) -> None:
    texts = {"some": ["One.", "Two.", "Else."], "most": ["One.", "Two.", "Three."], "none": ["Four.", "Five.", "Six."]}
    for name, said in texts.items():
        (tmp_path / name).write_bytes(paper(*said))
    found = made_from(paper("One.", "Two.", "Three."), [tmp_path / name for name in texts])
    assert [p.name for _c, p in found] == ["most", "some"]


def test_tracked_changes_are_read_as_a_reader_sees_them() -> None:
    """FALSIFIER: read every text run, and words moved elsewhere are there twice. The mark on a paragraph's own break
    (an empty ``w:del`` or ``w:moveFrom``) takes nothing with it."""
    by = 'w:id="1" w:author="Robin Vale" w:date="2026-01-05T10:00:00Z"'
    run = "<w:r><w:t>{}</w:t></w:r>".format
    words = ("One crate of tin.", "Forty crates of clay.", "Six crates of sand.")
    bodies = (
        f"<w:pPr><w:rPr><w:del {by}/></w:rPr></w:pPr>{run('One crate of ')}<w:del {by}><w:r><w:delText>tin</w:delText>"
        f"</w:r></w:del><w:ins {by}>{run('zinc')}</w:ins>{run('.')}",
        f'<w:pPr><w:rPr><w:moveFrom {by}/></w:rPr></w:pPr><w:moveFromRangeStart {by} w:name="m"/>'
        f'<w:moveFrom {by}>{run(words[1])}</w:moveFrom><w:moveFromRangeEnd w:id="1"/>',
        run(words[2]),
        f"<w:pPr><w:rPr><w:moveTo {by}/></w:rPr></w:pPr><w:moveTo {by}>{run(words[1])}</w:moveTo>",
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        body = "".join(f"<w:p>{b}</w:p>" for b in bodies)
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
    now = out.getvalue()
    assert text_of(now).split("\n") == ["One crate of zinc.", "", words[2], words[1]]
    said = [f"CHANGED, body 1: {words[0]}", "  NOW: One crate of zinc.", f"MOVED, body 3: {words[2]}"]
    assert compared(paper(*words), now).lines() == said, "two changed places: one of them is said to have moved"


@pytest.mark.parametrize("cells", [["0.00"], ["0.00", "Yes", "No", "Wren", "n/a"]])
def test_a_table_of_thousands_of_repeated_cells_is_compared_in_seconds(cells: list[str]) -> None:
    """47 seconds before. FALSIFIER: look through every pair of equal cells."""
    was = [cells[(n * n) % len(cells)] for n in range(8000)]
    now = [f"new {n}" if n % 400 == 7 else c for n, c in enumerate(was)]
    began = time.monotonic()
    got = compared(paper(*was), paper(*now))
    assert time.monotonic() - began < 15
    assert got.new == 20 and got.kept == 7980 and len(got.gone) == 20


@pytest.mark.parametrize(
    ("total", "parts", "prints", "why"),
    [
        ("-$300.00", ["$200", "-$500"], "Net ($300.00)", ""),
        ("$100,000", ["$100,000"], "One Hundred Thousand Dollars", ""),
        ("1,250", ["1,000", "250"], "1,250", ""),
        ("$300", ["$200", "-$500"], "$300", "its parts come to -$300.00"),
        ("$5.00", ["$5.00"], "$15.00", "code does not find it printed there"),
        ("$5.00", [], "$5.00", "code cannot read the total and each of its parts as one amount"),
        ("$5.00", ["$5.00"], None, ""),
    ],
)
def test_a_total_is_added_up_and_looked_for(total: str, parts: list[str], prints: str | None, why: str) -> None:
    assert money.total_wrong(total, parts, prints) == why
