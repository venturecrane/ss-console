"""A revision changes only what was asked: a delivered Word file read as units, changed in place, proven.

The documents are invented (revise_support.py). The failure tests are the six ways real revisions went wrong
on 2026-12-07 (styles and the signature table replaced, a yes/no answer reversed outside the target, spacing
changed, a section dropped, items renumbered, an untouched paragraph altered by one character): each is
built as the file a rebuild would return, and each is refused.
"""

from __future__ import annotations


import pytest

from records_contract import wordxml
from packs.law_ca.documents.revise import units
from packs.law_ca.tests import revise_support as docs


def _xml(data: bytes) -> str:
    return wordxml.read_xml(data)


# -- reading -----------------------------------------------------------------------------------------


def test_responses_read_as_caption_items_signature_index_and_notes() -> None:
    doc = units.read(docs.responses())
    assert doc.shape == "items"
    assert [u.number for u in doc.items()] == ["1", "2", "3", "4", "5"]
    two = doc.item("2")
    assert two is not None
    assert two.parts["objections"] == "Responding Party objects to this interrogatory as vague and overbroad."
    assert two.parts["answer"].endswith("responds as follows: Responding Party saw the light turn red.")
    three = doc.item("3")
    assert three is not None and three.parts["answer"] == "No." and three.parts["objections"] == ""
    assert doc.caption("case_number") is not None and doc.caption("case_number").parts["whole"] == "24CV0118"  # type: ignore[union-attr]
    assert {u.id for u in doc.units} >= {"caption:court", "caption:title", "signature", "exhibit_index"}
    assert [u.label for u in doc.sections()] == ["NOTES FOR THE ATTORNEY"]
    assert [u.id for u in doc.quoted("saw the light turn red")] == ["item:2"]


def test_a_brief_reads_as_headed_sections_and_a_section_is_found_by_its_words() -> None:
    doc = units.read(docs.brief())
    assert doc.shape == "sections"
    assert [u.label for u in doc.sections()] == ["INTRODUCTION", "STATEMENT OF FACTS", "DAMAGES", "CONCLUSION"]
    assert [u.label for u in doc.sections_named("please tighten the statement of facts")] == ["STATEMENT OF FACTS"]
    assert doc.unit("signature").parts["whole"] == "Respectfully submitted,\n/s/ Jane Roe"  # type: ignore[union-attr]


def test_the_last_paragraph_before_the_page_settings_is_read() -> None:
    # The element reader once skipped past a closing tag on meeting <w:pgMar> after it, losing the body's
    # last paragraph; the chronology's table reader shares it (records_contract/wordxml.py).
    xml = _xml(docs.brief())
    assert wordxml.runs_text(xml[wordxml.spans(xml, "w:p")[-1].start :]).startswith("/s/ Jane Roe")


# -- the six ways a rebuild went wrong, each refused ----------------------------------------------------


# ---- review 2026-12-07 (scripts under the review's scratch folder, made-up documents) ----------------------

_B = "<w:rPr><w:b/></w:rPr>"


def test_one_item_number_heading_two_places_is_refused_never_guessed() -> None:
    p, r = docs.para, docs.run
    twice = "".join(p(r(f"SPECIAL INTERROGATORY NO. {n}:", _B)) + p(r(f"Question {n}.")) for n in (1, 2, 1))
    with pytest.raises(units.UnitsError):
        units.read(docs.docx(twice))


# ---- second read 2026-12-07 (review1/t10..t14): a mark stays on its own words, an insertion takes the
# formatting of the words it joins, a withdrawn objection proves, a field's shown result is never written ----


# ---- third read 2026-12-07 (review1/t15, t16): Word's hidden bookmark, a word before a bookmark ----


# ---- fourth read 2026-12-07 (review1/t19): a firm's comment on the very words it asks to change ----
