"""The figures and dates the kinds' reviews read from a text (``proof/checks.py``)."""

from __future__ import annotations

from datetime import date

import pytest

from tasks.proof import checks

# ---- checks ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "sources",
    ["Total billed: 12500", "Total billed: $12,500", "billed 12,500.00 in all", "the bill was 12,500, plus costs"],
)
def test_a_figure_is_read_in_any_spelling_the_sources_state_it_in(sources):
    assert checks.money_in_sources(sources) == {1_250_000}


def test_dates_read_every_written_form():
    got = checks.dates("Seen 2026-01-15, again 2/3/2026 and on March 4, 2026; then Sept. 9, 2025.")
    assert got == [date(2026, 1, 15), date(2026, 2, 3), date(2026, 3, 4), date(2025, 9, 9)]


@pytest.mark.parametrize(
    "planted",
    [
        "Provider not identified in this chunk.",
        "The auditor flagged this visit.",
        "Counted by code from the record.",
        "As drafted by the model, the total is final.",
        "Per the job's rule, this page is omitted.",
        "The job's run ended before page 9.",
        "Omitted by a job rule.",
        "Two visits were read under the job.",
    ],
)
def test_system_vocabulary_in_firm_facing_text_is_caught(planted):
    assert checks.system_vocabulary(planted)


@pytest.mark.parametrize(
    "clean",
    [
        "Responding party answers as required by Code of Civil Procedure section 2030.050.",
        "The vehicle was the model year 2019 sedan; the make and the model of the vehicle are not disputed.",
        "Plaintiff could not perform the job's physical duties for six weeks.",
        # The firm's own tasks. FALSIFIER: add "task" beside "job" in ``checks._SYSTEM``.
        "The records task you assigned to Maria is done.",
        "The deadline is set under the task list.",
        "The task's budget was approved by the property manager.",
        "A task rule posted in the shop required two people on the ladder.",
        "Plaintiff could not perform the task's lifting component, or any task above the shoulder.",
        "He worked under the task order and was loaned to the task force.",
        "The task was assigned by his supervisor; the task ruled out was the overhead one.",
    ],
)
def test_a_firms_own_english_is_not_system_vocabulary(clean):
    assert checks.system_vocabulary(clean) == []


@pytest.mark.parametrize(
    "record",
    [
        "The order lists a diagnosis by code only. (Exhibit 8 - p. 1)",
        "The diagnosis was recorded by code alone. (Exhibit 7 - p. 2)",
        "The form gives the procedure by code number. (Exhibit 2 - p. 4)",
        "A physical therapy prescription dated 12/2/25 lists the diagnoses by code along with a handwritten entry. (Exhibit 7 - p. 1)",
        'The referral lists the diagnosis by code and the handwritten entry "cuff tear". (Exhibit 7 - p. 2)',
    ],
)
def test_a_records_own_by_code_wording_is_not_system_vocabulary(record):
    """A form that lists a diagnosis as a bare code is described in the
    record's own words; flagged, the review raised it on every round."""
    assert checks.system_vocabulary(record) == []


def test_by_code_as_the_systems_own_wording_is_still_caught():
    assert checks.system_vocabulary("The total was set by code.") == ["by code"]
    assert checks.system_vocabulary("Counted by code only from the record.") == ["counted by code"]


def test_a_sentinel_line_is_caught_and_prose_is_not():
    assert checks.sentinels("Body\n=== ATTORNEY NOTES ===\nmore") == ["=== ATTORNEY NOTES ==="]
    assert checks.sentinels("Equal signs == in prose are fine.") == []
