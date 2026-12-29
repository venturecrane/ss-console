"""records_contract.exhibits: the firm's exhibit names, numbers and record types, one copy for both routes.

The titles below are the shape the firm was delivered on every chronology through 2026-12-07 (the old route's
``tasks/stages/exhibits.py``); invented providers and dates only.
"""

from __future__ import annotations

from records_contract import exhibits as EX


def test_a_title_names_the_number_the_provider_its_first_and_last_dates_and_the_record_type() -> None:
    dates = EX.span(["2025-05-02", "2025-03-04", "2025-04-16"])
    title = EX.title(2, "Mesa Ortho", dates, EX.record_type(["Mesa Ortho Notes.pdf"]))
    assert title == "Exhibit 2 - Mesa Ortho - 03-04-2025 - 05-02-2025 (Medical Records)"
    assert EX.file_name(title) == f"{title}.pdf"
    assert EX.list_description(title) == "Mesa Ortho - 03-04-2025 - 05-02-2025 (Medical Records)"
    assert EX.number_of(EX.file_name(title)) == 2 and EX.number_of("Medical Chronology.docx") is None


def test_a_title_carries_its_span_as_the_firm_writes_it_and_one_with_none_is_told_apart() -> None:
    # The old route's rule: one date for a provider seen on one day, two otherwise. 2026-12-10: a workspace
    # title came out with no date.
    assert EX.span(["2025-03-04", "2025-03-04"]) == "03-04-2025"
    assert EX.span([], "2025-06-01") == "06-01-2025"
    assert EX.span(["9999-99-99"]) == "" and EX.us("") == ""
    one = EX.file_name(EX.title(1, "Clinic", EX.span(["2025-03-04"]), "Medical Records"))
    assert EX.dated(one) and EX.dated(one, ["2025-03-04"])
    assert EX.dated("Exhibit 1 - Clinic - 03-04-2025 - 03-09-2025 (Medical Records) (part 2).pdf")
    assert not EX.dated(EX.title(1, "Clinic", EX.span([]), "Medical Records"))
    assert not EX.dated("Exhibit 1 - Clinic - 03-04-2025 - 03-04-2025 (Medical Records).pdf")  # one day twice
    assert not EX.dated(one, ["2025-03-04", "2025-03-09"])  # the span is not the exhibit's dates
    assert not EX.dated(one, [])


def test_the_record_type_reads_the_names_of_the_files_held() -> None:
    assert EX.record_type(["Visit notes.pdf"]) == "Medical Records"
    assert EX.record_type(["Visit notes.pdf", "Itemized Bill.pdf"]) == "Medical Records & Bills"
    assert EX.record_type(["Certified records.pdf", "Ledger.pdf"]) == "Certified Medical Records"


def test_a_slash_or_colon_in_a_provider_never_reaches_the_file_name() -> None:
    assert EX.file_name("Exhibit 1 - A/B Clinic: East - 03-04-2025 (Medical Records)") == (
        "Exhibit 1 - A-B Clinic- East - 03-04-2025 (Medical Records).pdf"
    )


def test_providers_are_numbered_by_their_first_date_undated_last() -> None:
    firsts = {"Late PT": "2025-06-01", "Early ED": "2025-03-01", "No Date": "", "Mid Ortho": "2025-04-01"}
    assert EX.order(firsts) == ["Early ED", "Mid Ortho", "Late PT", "No Date"]
