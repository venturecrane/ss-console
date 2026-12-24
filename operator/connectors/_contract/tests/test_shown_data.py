"""Whether a library base shows another matter's data in a field or bound control (``records_contract.shown_data``),
decided from the file alone. Every name is made up."""

from __future__ import annotations

from records_contract import borrowed, shown_data
from test_borrowed import OTHER, _docx


def test_a_field_showing_a_custom_property_value_shows_another_matters_data():
    data = _docx(shows="Jane Doe")  # ClientName, a custom property, shown in the body
    assert shown_data.shows_text(data) and shown_data.shows_removed(data)


def test_unseen_words_shown_in_capitals_with_other_spacing_are_the_same_value():
    assert shown_data.shows_removed(_docx(shows="JANE   doe"))


def test_a_case_system_id_shown_is_another_matters_whatever_the_field_reads():
    assert shown_data.shows_removed(_docx(shows=f"Ref {OTHER}"))


def test_the_firms_name_from_a_describing_property_is_not_judged_matter_data():
    """The company is the firm's own name as often as not: equality with a describing property decides nothing."""
    data = _docx(shows="Example Firm LLP")
    assert shown_data.shows_text(data) and not shown_data.shows_removed(data)


def test_words_typed_and_not_shown_by_a_field_are_not_this_rules_and_a_reset_keeps_its_answer():
    assert not shown_data.shows_text(_docx(shows="Jane Doe", hidden=False))
    data = _docx(shows="Jane Doe")
    clean = borrowed.reset(data, own=False)
    assert shown_data.shows_text(clean) and not shown_data.shows_removed(clean)  # the store is gone, the words stay
