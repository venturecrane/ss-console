"""A rendered document carries no mark of ours in any part (records_contract.file_marks).

The starter once named its author "SMD Operator", its keyword "smd-starter-template", its comment "SMD
starter template." and its eight role styles "SMD Body" and so on; every document rendered on it, and on
every firm template filed from it, carried them into the firm's system. Proven on the four classes the
product pin renders, and on a base made by the old starter.
"""

from __future__ import annotations

import io

import docx
import pytest

from records_contract import file_marks
from smokeball_connector import letterhead
from smokeball_connector.docx_format import render_document
from smokeball_connector.docx_format_types import LEGACY_STYLE_NAMES, NAMED_STYLES
from test_render_product_defaults_unchanged import FIXTURES


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_a_render_on_the_starter_carries_no_mark_of_ours(name):
    md, cls = FIXTURES[name]
    blob, _ = render_document(md, cls, None)
    assert [m.line() for m in file_marks.marks_in(blob)] == []


def _old_starter() -> bytes:
    """A template the old starter made: its properties and its role styles under the old names."""
    d = docx.Document()
    for old in LEGACY_STYLE_NAMES:
        d.styles.add_style(old, 1)
    cp = d.core_properties
    cp.author, cp.keywords, cp.comments = "SMD Operator", "smd-starter-template", "SMD starter template. Edit it."
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_a_render_on_a_template_the_old_starter_made_carries_none_of_its_marks():
    base = _old_starter()
    assert file_marks.marks_in(base)  # the falsifier: the base does carry them
    md, cls = FIXTURES["memo"]
    blob, report = render_document(md, cls, base)
    assert [m.line() for m in file_marks.marks_in(blob)] == []
    names = {s.name for s in docx.Document(io.BytesIO(blob)).styles}
    assert set(NAMED_STYLES) <= names and not names & set(LEGACY_STYLE_NAMES)
    assert any("marks of ours" in n for n in report.notes)


def test_a_template_the_old_starter_made_is_still_known_as_the_starter():
    assert letterhead.is_starter_derived(docx.Document(io.BytesIO(_old_starter())))
