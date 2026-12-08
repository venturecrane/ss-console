"""A revision changes only what was asked: a delivered Word file read as units, changed in place, proven.

The documents are invented (revise_support.py). The failure tests are the six ways real revisions went wrong
on 2026-12-07 (styles and the signature table replaced, a yes/no answer reversed outside the target, spacing
changed, a section dropped, items renumbered, an untouched paragraph altered by one character): each is
built as the file a rebuild would return, and each is refused.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from packs.law_ca import wordxml
from packs.law_ca.documents.revise import units
from packs.law_ca.documents.revise.apply import ApplyError, Change, apply
from packs.law_ca.documents.revise.prove import Unproven, prove
from packs.law_ca.tests import revise_support as docs


def _xml(data: bytes) -> str:
    return wordxml.read_xml(data)


def _swap(data: bytes, old: str, new: str, count: int = 1) -> bytes:
    xml = _xml(data)
    assert old in xml, old
    return wordxml.with_xml(data, xml.replace(old, new, count))


def _with_part(data: bytes, name: str, content: bytes) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for info in source.infolist():
            out.writestr(info, content if info.filename == name else source.read(info.filename))
    return buffer.getvalue()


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
    # last paragraph; the chronology's table reader shares it (packs/law_ca/wordxml.py).
    xml = _xml(docs.brief())
    assert wordxml.runs_text(xml[wordxml.spans(xml, "w:p")[-1].start :]).startswith("/s/ Jane Roe")


# -- applying and proving what was asked -------------------------------------------------------------

SHORTEN = Change("item:2", "objections", "shorten", "Responding Party objects to this interrogatory as vague.")
ANSWER = Change("item:5", "answer", "replace", "Yes, on March 3, 2024.\nThe records are produced as Exhibit A.")


def test_asked_changes_are_written_in_place_and_proven() -> None:
    before = docs.responses()
    changes = [SHORTEN, ANSWER, Change("caption:case_number", "whole", "caption_field", "24CV0118-A")]
    after = apply(before, changes)
    prove(before, after, changes)
    doc = units.read(after)
    assert doc.item("2").parts["objections"] == SHORTEN.text  # type: ignore[union-attr]
    assert doc.item("5").parts["answer"] == ANSWER.text  # type: ignore[union-attr]
    assert doc.caption("case_number").parts["whole"] == "24CV0118-A"  # type: ignore[union-attr]
    xml = _xml(after)
    assert "Case No.: 24CV0118-A" in wordxml.text_of(xml)
    # The answer's new paragraphs keep the answer's double spacing and its first run's formatting.
    five = doc.pieces("item:5", "answer")
    for piece in five:
        p = xml[piece.span.start : piece.span.end]
        assert wordxml.first(p, "w:pPr") == docs.DOUBLE
        assert wordxml.first(p, "w:rPr") == docs.PLAIN


def test_a_response_sharing_its_heading_paragraph_keeps_the_heading() -> None:
    before = docs.responses()
    change = Change("item:3", "answer", "replace", "Yes.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert "RESPONSE TO SPECIAL INTERROGATORY NO. 3: Yes." in wordxml.text_of(xml)
    assert (
        '<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">RESPONSE TO SPECIAL INTERROGATORY NO. 3:</w:t></w:r>'
        in xml
    )


def test_an_appended_item_is_the_last_one_copied_and_numbered_one_more() -> None:
    before = docs.responses()
    parts = {
        "request": "State whether fact number 6 is true.",
        "objections": "Responding Party objects to this interrogatory as compound.",
        "answer": "No.",
    }
    change = Change("item:6", "whole", "append_item", parts=parts)
    after = apply(before, [change])
    prove(before, after, [change])
    six = units.read(after).item("6")
    assert six is not None and six.parts["answer"] == "No." and six.parts["request"] == parts["request"]
    assert "RESPONSE TO SPECIAL INTERROGATORY NO. 6:" in wordxml.text_of(_xml(after))


def test_a_section_of_a_brief_is_rewritten_and_the_rest_proven() -> None:
    before = docs.brief()
    change = Change("section:3", "whole", "shorten", "Plaintiff's medical bills total.")
    after = apply(before, [change])
    prove(before, after, [change])
    assert units.read(after).unit("section:3").parts["whole"] == "Plaintiff's medical bills total."  # type: ignore[union-attr]


_LEAD_IN = '<w:t xml:space="preserve">Without waiving said objections, Responding Party responds as follows: </w:t>'


def test_a_change_inside_the_highlighted_answer_keeps_the_highlight_and_the_lead_in_bytes() -> None:
    """Our own first drafts: a plain lead-in and a highlighted answer. Revisable, each in its own formatting."""
    before = docs.responses()
    change = Change(
        "item:4", "answer", "replace", "Without waiving said objections, Responding Party responds as follows: No."
    )
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert _LEAD_IN in xml
    assert f'{docs.HIGHLIGHT}<w:t xml:space="preserve">No.</w:t>' in xml
    assert units.read(after).item("4").parts["answer"].endswith("as follows: No.")  # type: ignore[union-attr]


def test_a_change_across_the_boundary_takes_the_formatting_of_the_words_it_replaces() -> None:
    before = docs.responses()
    change = Change("item:4", "answer", "replace", "Without waiving said objections, Responding Party responds No.")
    after = apply(before, [change])
    prove(before, after, [change])
    assert units.read(after).item("4").parts["answer"] == change.text  # type: ignore[union-attr]


def test_a_section_with_plain_and_bold_words_changes_its_plain_sentence_and_keeps_the_bold_one() -> None:
    before = docs.brief()
    change = Change(
        "section:2",
        "whole",
        "replace",
        "The defendant ran the light. Plaintiff was stopped.\nTwo witnesses saw the collision.",
    )
    after = apply(before, [change])
    prove(before, after, [change])
    assert f'{docs.BOLD}<w:t xml:space="preserve">Plaintiff was stopped.</w:t>' in _xml(after)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (Change("item:9", "answer", "replace", "Yes."), "no_such_unit"),
        (Change("item:2", "verification", "replace", "x"), "no_such_part"),
        (
            Change("item:7", "whole", "append_item", parts={"request": "r", "objections": "o", "answer": "a"}),
            "not_last_plus_one",
        ),
        (Change("item:6", "whole", "append_item", parts={"answer": "a"}), "parts_missing"),
    ],
)
def test_a_change_code_cannot_make_exactly_is_refused(change: Change, code: str) -> None:
    with pytest.raises(ApplyError) as refused:
        apply(docs.responses(), [change])
    assert refused.value.code == code


# -- the six ways a rebuild went wrong, each refused ----------------------------------------------------


def _asked() -> tuple[bytes, bytes, list[Change]]:
    before = docs.responses()
    return before, apply(before, [SHORTEN]), [SHORTEN]


def test_replaced_styles_are_refused() -> None:
    before, after, changes = _asked()
    rebuilt = _with_part(after, "word/styles.xml", docs.STYLES.replace("<w:caps/>", "").encode())
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, changes)
    assert refused.value.code == "part_changed"


def test_a_replaced_signature_table_is_refused() -> None:
    before, after, changes = _asked()
    rebuilt = _swap(
        after,
        '<w:tblStyle w:val="TableGrid"/></w:tblPr><w:tr><w:tc><w:tcPr><w:tcW w:w="4680" w:type="dxa"/></w:tcPr><w:p><w:pPr/><w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">By:',
        '<w:tblStyle w:val="PlainTable"/></w:tblPr><w:tr><w:tc><w:tcPr><w:tcW w:w="4680" w:type="dxa"/></w:tcPr><w:p><w:pPr/><w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">By:',
    )
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, changes)
    assert refused.value.code == "outside_changed"


def test_a_yes_no_answer_reversed_outside_the_target_is_refused() -> None:
    before, after, changes = _asked()
    rebuilt = _swap(
        after,
        '<w:highlight w:val="yellow"/><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">Yes.',
        '<w:highlight w:val="yellow"/><w:sz w:val="24"/></w:rPr><w:t xml:space="preserve">No.',
    )
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, changes)
    assert refused.value.code == "unasked_change"


def test_changed_spacing_is_refused_outside_and_inside_the_target() -> None:
    before, after, changes = _asked()
    xml = _xml(after)
    last = xml.rindex('<w:spacing w:line="480" w:lineRule="auto"/>')
    outside = wordxml.with_xml(after, xml[:last] + '<w:spacing w:line="240" w:lineRule="auto"/>' + xml[last + 43 :])
    with pytest.raises(Unproven) as refused:
        prove(before, outside, changes)
    assert refused.value.code == "outside_changed"
    target = units.read(after).pieces("item:2", "objections")[0].span
    p = xml[target.start : target.end]
    inside = wordxml.with_xml(
        after, xml[: target.start] + p.replace('w:line="480"', 'w:line="240"') + xml[target.end :]
    )
    with pytest.raises(Unproven) as refused:
        prove(before, inside, changes)
    assert refused.value.code == "formatting_changed"


def test_a_dropped_section_is_refused() -> None:
    before = docs.brief()
    change = Change("section:1", "whole", "shorten", "A collision on Main Street.")
    after = apply(before, [change])
    xml = _xml(after)
    damages = units.read(after).region("section:3")
    rebuilt = wordxml.with_xml(after, xml[: damages.start] + xml[damages.end :])
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, [change])
    assert refused.value.code == "units_changed"


def test_renumbered_items_are_refused() -> None:
    before, after, changes = _asked()
    rebuilt = _swap(after, "INTERROGATORY NO. 5:", "INTERROGATORY NO. 6:", 2)
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, changes)
    assert refused.value.code == "units_changed"


def test_one_character_in_an_untouched_paragraph_is_refused() -> None:
    before, after, changes = _asked()
    rebuilt = _swap(after, "Mesa Clinic records", "Mesa Clinic record.")
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, changes)
    assert refused.value.code == "unasked_change"


def test_a_written_change_no_admitted_change_names_is_refused() -> None:
    before = docs.responses()
    after = apply(before, [SHORTEN, ANSWER])
    with pytest.raises(Unproven) as refused:
        prove(before, after, [SHORTEN])  # the answer to 4 changed, and only 2's objections were admitted
    assert refused.value.code == "unasked_change"


def test_a_target_whose_bold_is_dropped_is_refused() -> None:
    before = docs.responses()
    change = Change("item:3", "answer", "replace", "Yes.")
    after = apply(before, [change])
    rebuilt = _swap(
        after,
        '<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">RESPONSE TO SPECIAL INTERROGATORY NO. 3:',
        '<w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">RESPONSE TO SPECIAL INTERROGATORY NO. 3:',
    )
    with pytest.raises(Unproven) as refused:
        prove(before, rebuilt, [change])
    assert refused.value.code == "formatting_changed"


# ---- review 2026-12-07 (scripts under the review's scratch folder, made-up documents) ----------------------

_B = "<w:rPr><w:b/></w:rPr>"
_FOOTNOTE = '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteReference w:id="1"/></w:r>'
_INSERT = '<w:ins w:id="9" w:author="Firm"><w:r><w:t xml:space="preserve"> pending insert</w:t></w:r></w:ins>'


def _set(*answer_paragraphs: str, item2: tuple[str, ...] = ("Answer two.",)) -> bytes:
    p, r = docs.para, docs.run
    body = p(r("RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", _B))
    body += p(r("SPECIAL INTERROGATORY NO. 1:", _B)) + p(r("State all facts."))
    body += p(r("RESPONSE TO SPECIAL INTERROGATORY NO. 1:", _B)) + "".join(answer_paragraphs)
    body += p(r("SPECIAL INTERROGATORY NO. 2:", _B)) + p(r("Identify witnesses."))
    body += p(r("RESPONSE TO SPECIAL INTERROGATORY NO. 2:", _B)) + "".join(p(r(t)) for t in item2)
    return docs.docx(body + p(r("Dated: December 1, 2026")))


def test_a_sentence_in_an_answer_that_opens_with_another_items_label_is_no_item_of_its_own() -> None:
    """Finding 1: "Special Interrogatory No. 1 asks ..." inside answer 2 was read as a second item:1, and a
    change to No. 1 was written into No. 2 with the proof passing."""
    refers = "Special Interrogatory No. 1 asks for the same facts; Responding Party refers to that response."
    before = _set(docs.para(docs.run("Answer one.")), item2=(refers, "Answer two continues."))
    doc = units.read(before)
    assert [u.id for u in doc.items()] == ["item:1", "item:2"]
    change = Change("item:1", "whole", "replace", "Answer one, amended.")
    after = apply(before, [change])
    prove(before, after, [change])
    assert units.read(after).item("2").parts["answer"] == f"{refers}\nAnswer two continues."  # type: ignore[union-attr]


def test_one_item_number_heading_two_places_is_refused_never_guessed() -> None:
    p, r = docs.para, docs.run
    twice = "".join(p(r(f"SPECIAL INTERROGATORY NO. {n}:", _B)) + p(r(f"Question {n}.")) for n in (1, 2, 1))
    with pytest.raises(units.UnitsError):
        units.read(docs.docx(twice))


def test_an_unchanged_paragraph_is_kept_byte_for_byte_and_a_rich_one_is_never_rewritten() -> None:
    """Finding 2: replacing paragraph 2 of an answer flattened paragraph 1, dropping its italics, a footnote
    reference and a tracked insertion, and the proof passed."""
    rich = docs.para(
        docs.run("Responding Party relies on "),
        docs.run("Smith v. Jones", "<w:rPr><w:i/></w:rPr>"),
        docs.run(" (2001)."),
        _FOOTNOTE,
        _INSERT,
    )
    before = _set(rich, docs.para(docs.run("Second paragraph old.")))
    first_line = units.read(before).item("1").parts["answer"].split("\n")[0]  # type: ignore[union-attr]
    change = Change("item:1", "answer", "replace", f"{first_line}\nSecond paragraph new.")
    after = apply(before, [change])
    prove(before, after, [change])
    assert rich in _xml(after)  # the rich paragraph exactly as the firm had it
    with pytest.raises(ApplyError) as refused:  # its words changed while it holds a tracked change: held
        apply(before, [Change("item:1", "answer", "replace", "Responding Party relies on nothing.\nSecond.")])
    assert refused.value.code == "locked_content"


_ITALIC = "<w:rPr><w:i/></w:rPr>"


def test_an_italic_case_name_stays_untouched_while_the_paragraphs_other_sentence_changes() -> None:
    case = docs.run("Smith v. Jones", _ITALIC)
    before = _set(docs.para(docs.run("Responding Party relies on "), case, docs.run(" (2001). The ruling is final.")))
    change = Change(
        "item:1", "answer", "replace", "Responding Party relies on Smith v. Jones (2001). The ruling is binding."
    )
    after = apply(before, [change])
    prove(before, after, [change])
    assert case in _xml(after) and units.read(after).item("1").parts["answer"] == change.text  # type: ignore[union-attr]


def test_a_footnote_reference_in_an_unchanged_span_survives_a_change_after_it() -> None:
    before = _set(
        docs.para(docs.run("Responding Party relies on the report"), _FOOTNOTE, docs.run(". It was filed late."))
    )
    change = Change("item:1", "answer", "replace", "Responding Party relies on the report. It was filed on time.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index("relies on the report") < xml.index("footnoteReference") < xml.index("filed on time")


def test_a_change_that_would_take_a_footnote_reference_with_it_is_held() -> None:
    before = _set(
        docs.para(docs.run("Responding Party relies on the report"), _FOOTNOTE, docs.run(". It was filed late."))
    )
    with pytest.raises(ApplyError) as refused:
        apply(before, [Change("item:1", "answer", "replace", "Responding Party relies on it was filed late.")])
    assert refused.value.code == "locked_content"


def test_a_changed_part_that_lost_a_footnote_reference_is_not_proven() -> None:
    rich = docs.para(docs.run("Responding Party relies on the report."), _FOOTNOTE)
    before = _set(rich)
    after = _swap(before, _FOOTNOTE, "")
    with pytest.raises(Unproven) as refused:
        prove(before, after, [Change("item:1", "answer", "replace", "Responding Party relies on the report.")])
    assert refused.value.code == "content_lost"


def test_new_index_lines_are_added_after_a_firm_index_whose_lines_mix_formatting_and_those_stay_as_they_were() -> None:
    """A first draft's index on a firm base whose index lines carry mixed formatting: its own lines are never
    rewritten (byte for byte), and code's new lines take the last line's paragraph and first-run formatting."""
    p, r = docs.para, docs.run
    mixed = p(r("EXHIBIT A: ", _B), r("MEDICAL RECORDS", "<w:rPr><w:i/></w:rPr>"))
    before = docs.docx(
        p(r("RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", _B))
        + p(r("SPECIAL INTERROGATORY NO. 1:", _B))
        + p(r("State all facts."))
        + p(r("Dated: December 1, 2026"))
        + p(r("INDEX OF EXHIBITS", _B))
        + mixed
    )
    old = units.read(before).unit("exhibit_index").parts["whole"]  # type: ignore[union-attr]
    change = Change("exhibit_index", "whole", "replace", f"{old}\nEXHIBIT B: MEDICAL BILLS\n1. Mesa bill.pdf (1 page)")
    after = apply(before, [change])
    prove(before, after, [change])
    assert mixed in _xml(after)
    assert units.read(after).unit("exhibit_index").parts["whole"].splitlines()[-2:] == [  # type: ignore[union-attr]
        "EXHIBIT B: MEDICAL BILLS",
        "1. Mesa bill.pdf (1 page)",
    ]


# ---- second read 2026-12-07 (review1/t10..t14): a mark stays on its own words, an insertion takes the
# formatting of the words it joins, a withdrawn objection proves, a field's shown result is never written ----


def _answer1(before: bytes) -> str:
    return units.read(before).item("1").parts["answer"]  # type: ignore[union-attr]


def test_a_sentence_added_after_a_footnote_reference_leaves_the_reference_on_its_own_sentence() -> None:
    before = _set(docs.para(docs.run("Smith testified at length."), _FOOTNOTE))
    change = Change("item:1", "answer", "add_sentence", _answer1(before) + " He also said the light was red.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index("at length.") < xml.index("footnoteReference") < xml.index("He also said")
    assert _answer1(after) == change.text


def test_a_file_whose_footnote_reference_moved_onto_new_words_is_not_proven() -> None:
    before = _set(docs.para(docs.run("Smith testified at length."), _FOOTNOTE))
    change = Change("item:1", "answer", "add_sentence", "Smith testified at length. He also said so.")
    after = _swap(
        before,
        '<w:t xml:space="preserve">Smith testified at length.</w:t>',
        '<w:t xml:space="preserve">Smith testified at length. He also said so.</w:t>',
    )
    with pytest.raises(Unproven) as refused:
        prove(before, after, [change])
    assert refused.value.code == "content_lost"


def test_words_joined_to_the_word_before_a_footnote_reference_are_held() -> None:
    before = _set(docs.para(docs.run("Smith testified at length"), _FOOTNOTE, docs.run(".")))
    with pytest.raises(ApplyError) as refused:
        apply(before, [Change("item:1", "answer", "replace", "Smith testified at lengths.")])
    assert refused.value.code == "locked_content"


def test_words_added_after_a_bookmarked_phrase_are_written_outside_the_bookmark() -> None:
    start, end = '<w:bookmarkStart w:id="5" w:name="Place"/>', '<w:bookmarkEnd w:id="5"/>'
    before = _set(
        docs.para(docs.run("The collision occurred "), start, docs.run("at Main and 1st"), end, docs.run("."))
    )
    change = Change("item:1", "answer", "replace", "The collision occurred at Main and 1st in Phoenix.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index("at Main and 1st<") < xml.index(end) < xml.index(" in Phoenix")


def test_words_added_at_the_start_of_a_highlighted_answer_are_highlighted() -> None:
    before = docs.responses()
    change = Change(
        "item:4",
        "answer",
        "replace",
        "Without waiving said objections, Responding Party responds as follows: On March 3, 2024, Yes.",
    )
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert _LEAD_IN in xml
    assert f'{docs.HIGHLIGHT}<w:t xml:space="preserve">On March 3, 2024, Yes.</w:t>' in xml


def test_a_file_whose_added_words_did_not_take_the_highlight_is_not_proven() -> None:
    before = docs.responses()
    change = Change(
        "item:1", "answer", "replace", "Without waiving said objections, Responding Party responds as follows: Now Yes."
    )
    after = _swap(before, _LEAD_IN, _LEAD_IN.replace("as follows: ", "as follows: Now "))  # item 1's lead-in
    with pytest.raises(Unproven) as refused:
        prove(before, after, [change])
    assert refused.value.code == "formatting_changed"


def test_withdrawn_objections_are_written_and_proven() -> None:
    before = docs.responses()
    change = Change("item:1", "objections", "replace", "")  # item 1: a highlighted answer, as in t11
    after = apply(before, [change])
    prove(before, after, [change])
    assert "objects" not in units.read(after).item("1").parts["whole"]  # type: ignore[union-attr]


_FIELD = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> DATE \\@ "MMMM d, yyyy" </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
)


def test_a_fields_shown_result_is_never_written_and_a_file_that_changed_it_is_not_proven() -> None:
    shown = docs.run("December 1, 2026")
    end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    before = _set(docs.para(docs.run("Served on "), _FIELD, shown, end, docs.run(".")))
    change = Change("item:1", "answer", "replace", "Served on December 8, 2026.")
    with pytest.raises(ApplyError) as refused:
        apply(before, [change])
    assert refused.value.code == "locked_content"
    after = _swap(before, ">December 1, 2026<", ">December 8, 2026<")
    with pytest.raises(Unproven) as unproven:
        prove(before, after, [change])
    assert unproven.value.code == "content_lost"
    other = Change("item:1", "answer", "replace", "Served on December 1, 2026, by mail.")
    after = apply(before, [other])
    prove(before, after, [other])
    assert _answer1(after) == other.text


def test_words_in_a_run_that_also_holds_a_tab_or_a_break_are_changed_and_the_tab_kept() -> None:
    tabbed = (
        '<w:r><w:t xml:space="preserve">Yes.</w:t><w:tab/><w:t xml:space="preserve">Plaintiff was hurt.</w:t></w:r>'
    )
    before = _set(docs.para(tabbed))
    change = Change("item:1", "answer", "replace", _answer1(before).replace("hurt", "injured"))
    after = apply(before, [change])
    prove(before, after, [change])
    assert '<w:t xml:space="preserve">Yes.</w:t><w:tab/><w:t xml:space="preserve">Plaintiff was injured.</w:t>' in _xml(
        after
    )


# ---- third read 2026-12-07 (review1/t15, t16): Word's hidden bookmark, a word before a bookmark ----

_GOBACK = '<w:bookmarkStart w:id="0" w:name="_GoBack"/><w:bookmarkEnd w:id="0"/>'


@pytest.mark.parametrize(
    "new",
    ["Plaintiff was injured badly in the crash.", "Plaintiff suffered serious injuries in the crash."],
)
def test_words_beside_or_across_words_hidden_bookmark_change_and_the_bookmark_stays(new: str) -> None:
    """Word writes _GoBack where someone last edited: the words on either side of it were frozen."""
    before = _set(docs.para(docs.run("Plaintiff was hurt"), _GOBACK, docs.run(" badly in the crash.")))
    change = Change("item:1", "answer", "replace", new)
    after = apply(before, [change])
    prove(before, after, [change])
    assert _GOBACK in _xml(after) and _answer1(after) == new


_PLACE = ('<w:bookmarkStart w:id="5" w:name="Place"/>', '<w:bookmarkEnd w:id="5"/>')


def _placed() -> bytes:
    start, end = _PLACE
    return _set(docs.para(docs.run("The collision occurred "), start, docs.run("at Main and 1st"), end, docs.run(".")))


def test_a_word_added_before_a_bookmarked_phrase_goes_before_the_bookmark() -> None:
    before = _placed()
    change = Change("item:1", "answer", "replace", "The collision occurred right at Main and 1st.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index("right ") < xml.index(_PLACE[0]) < xml.index("at Main and 1st")


def test_a_file_whose_bookmark_start_moved_onto_a_new_word_is_not_proven() -> None:
    before = _placed()
    change = Change("item:1", "answer", "replace", "The collision occurred right at Main and 1st.")
    after = _swap(before, ">at Main and 1st<", ">right at Main and 1st<")
    with pytest.raises(Unproven) as refused:
        prove(before, after, [change])
    assert refused.value.code == "content_lost"


# ---- fourth read 2026-12-07 (review1/t19): a firm's comment on the very words it asks to change ----

_COMMENT = ('<w:commentRangeStart w:id="3"/>', '<w:commentRangeEnd w:id="3"/>')


def _commented() -> bytes:
    start, end = _COMMENT
    return _set(docs.para(docs.run("Plaintiff was "), start, docs.run("hurt"), end, docs.run(" in the crash.")))


def test_the_commented_words_change_and_the_comment_stays_around_them() -> None:
    before = _commented()
    change = Change("item:1", "answer", "replace", "Plaintiff was injured in the crash.")
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index(_COMMENT[0]) < xml.index(">injured<") < xml.index(_COMMENT[1])


def test_a_change_crossing_a_comments_mark_is_held() -> None:
    with pytest.raises(ApplyError) as refused:
        apply(_commented(), [Change("item:1", "answer", "replace", "Plaintiff suffered in the crash.")])
    assert refused.value.code == "locked_content"


_REFERENCE = '<w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr><w:commentReference w:id="3"/></w:r>'


@pytest.mark.parametrize(
    "words,new",
    [
        (("hurt",), "Plaintiff was injured in the crash."),
        (("hurt badly",), "Plaintiff was hurt seriously in the crash."),
    ],
)
def test_the_last_commented_word_changes_beside_words_comment_reference_mark(words: tuple[str], new: str) -> None:
    """Last read: Word writes the comment's reference mark straight after its end; changing the comment's
    last word met that mark and held."""
    start, end = _COMMENT
    before = _set(
        docs.para(docs.run("Plaintiff was "), start, docs.run(words[0]), end, _REFERENCE, docs.run(" in the crash."))
    )
    change = Change("item:1", "answer", "replace", new)
    after = apply(before, [change])
    prove(before, after, [change])
    xml = _xml(after)
    assert xml.index(start) < xml.index(end) < xml.index(_REFERENCE) < xml.index(" in the crash.")
    assert _answer1(after) == new
