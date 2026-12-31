"""The firm's chronology base must be in the short form before anything is read (short_form.py).

Made-up bases only: a short-form base (chron_support.SHORT_FORM_BASE), and the wrong form a firm's library
held on 2026-12-08, a landscape page with one four-column narrative table.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.chronology import paper, short_form
from packs.law_ca.tests import chron_support as cs
from document_deliverables.runs.api import Done, NeedHelp


def _landscape(docx: bytes) -> bytes:
    """The Word file with its page set landscape, as Word writes it."""
    import io
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = data.replace(
                    b"<w:sectPr/>", b'<w:sectPr><w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/></w:sectPr>'
                )
            dst.writestr(name, data)
    return out.getvalue()


#: The wrong form: a landscape page with one four-column narrative table under a title.
LANDSCAPE = _landscape(paper.docx([("title", "Medical Chronology"),
                                   ("table", [["Date", "Provider", "Narrative", "Source"], ["x", "x", "x", "x"]])]))  # fmt: skip


def _base(blocks: list) -> bytes:
    return paper.docx(blocks)


def test_a_short_form_base_passes() -> None:
    assert short_form.problems(cs.SHORT_FORM_BASE) == []


def test_the_wrong_form_names_every_section_it_lacks() -> None:
    found = short_form.problems(LANDSCAPE)
    assert found[0] == "its page is landscape, not portrait"
    assert len(found) == 1 + len(short_form.SECTIONS)
    assert short_form.problems(_landscape(cs.SHORT_FORM_BASE)) == ["its page is landscape, not portrait"]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda b: [x for x in b if x != ("heading", "Diagnostic Highlights")], '"Diagnostic Highlights" heading'),
        (
            lambda b: [
                ("table", [["A", "B", "C"], ["x", "y", "z"]])
                if x == ("table", [["Item", "Summary"], ["x", "x"]])
                else x
                for x in b
            ],
            '"Medical Summary" is a table of 3 columns, not 2',
        ),  # fmt: skip
        (
            lambda b: [x for x in b if x != ("table", [["Date", "Study", "Finding"], ["x", "x", "x"]])],
            '"Diagnostic Highlights" is not followed by a table',
        ),
        (lambda b: [b[0], *b[3:], *b[1:3]], '"Treatment Timeline" heading after the sections before it'),
    ],
)
def test_a_base_missing_one_part_of_the_short_form_is_named(change, why: str) -> None:
    blocks = [
        ("title", "Medical Chronology"),
        ("heading", "Records Reviewed and Limitations"), ("line", "Reviewed."),
        ("heading", "Treatment Timeline"), ("line", ""),
        ("heading", "Past Treatment History"), ("table", [["Date", "Treatment"], ["x", "x"]]),
        ("heading", "Diagnostic Highlights"), ("table", [["Date", "Study", "Finding"], ["x", "x", "x"]]),
        ("heading", "Medical Summary"), ("table", [["Item", "Summary"], ["x", "x"]]),
        ("heading", "Exhibit List"),
    ]  # fmt: skip
    assert short_form.problems(_base(blocks)) == []
    assert any(why in p for p in short_form.problems(_base(change(blocks)))), short_form.problems(_base(change(blocks)))


def test_a_task_on_a_base_in_another_form_stops_before_anything_is_read(tmp_path: Path) -> None:
    """FALSIFIER: without the library step's check the job reads, pays and writes in the wrong form."""
    ctx = cs.Ctx(tmp_path, base=paper.docx([("title", "Medical Chronology"),
                                             ("table", [["Date", "Provider", "Narrative", "Source"], ["x"] * 4])]))  # fmt: skip
    step, outcome = cs.run(ctx)
    assert step == "library" and isinstance(outcome, NeedHelp) and outcome.stop_code == short_form.STOP, outcome
    assert "Chronology base.docx" in outcome.tried and '"Medical Summary"' in outcome.tried
    assert ctx.calls == [], "nothing read, nothing paid"


def test_a_short_form_base_goes_on_to_read(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx, until="library")
    assert step == "library" and isinstance(outcome, Done)


def test_a_folder_with_one_good_base_among_others_passes_and_an_empty_one_stops(tmp_path: Path) -> None:
    (tmp_path / "old.docx").write_bytes(LANDSCAPE)
    (tmp_path / "new.docx").write_bytes(cs.SHORT_FORM_BASE)
    assert short_form.check_base(tmp_path) == ""
    empty = tmp_path / "none"
    empty.mkdir()
    assert short_form.check_base(empty) == "the firm's base folder holds no Word file"
    (empty / "broken.docx").write_bytes(b"not a zip")
    assert "cannot be read as a Word file" in short_form.check_base(empty)


def _renamed(docx: bytes, old: bytes, new: bytes) -> bytes:
    """The Word file with one heading's words changed: an older base in another form."""
    import io
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            dst.writestr(name, data.replace(old, new) if name == "word/document.xml" else data)
    return out.getvalue()


#: An older base: the short form's layout with its "Medical Summary" heading called "Narrative".
OLD_BASE = _renamed(cs.SHORT_FORM_BASE, b"Medical Summary", b"Narrative")


def test_the_chosen_base_is_the_first_that_passes_wherever_it_sorts(tmp_path: Path) -> None:
    assert short_form.problems(OLD_BASE), "the older base is not in the short form"
    (tmp_path / "1 older base.docx").write_bytes(OLD_BASE)
    (tmp_path / "2 current base.docx").write_bytes(cs.SHORT_FORM_BASE)
    (tmp_path / "3 landscape base.docx").write_bytes(LANDSCAPE)
    chosen, lacks = short_form.choose_base(tmp_path)
    assert chosen is not None and chosen.name == "2 current base.docx" and lacks == ""


def test_compose_builds_on_the_base_the_library_step_passed_and_the_composer_sees_only_it(tmp_path: Path) -> None:
    # The base folder holds an older base sorted before the short-form one and another after it: the library
    # check passes on the middle one, and the chronology is built on it, never on the first file by name.
    folder = tmp_path / "firm_base"
    folder.mkdir()
    (folder / "A older base.docx").write_bytes(OLD_BASE)  # sorts before "Chronology base.docx"
    (folder / "Zz landscape base.docx").write_bytes(LANDSCAPE)
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    bases = {n: d for n, d in ctx.given["compose"].items() if n.startswith("base/")}
    assert bases == {"base/Chronology base.docx": cs.SHORT_FORM_BASE}, "the chosen base alone"
    assert ctx.results["library"]["base_file"] == "Chronology base.docx"
