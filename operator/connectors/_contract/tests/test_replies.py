"""A records reply's sentences, from the send's values only (records_contract.replies), and the own-words test."""

from __future__ import annotations

from records_contract import asked, limits, replies

POLICE = {"name": "Police Report.pdf", "folder": "Investigation", "pages": "", "page_count": 6}
ER = {"name": "ER Records - Mercy.pdf", "folder": "Medical/Mercy", "pages": "", "page_count": 41}
CUT = {"name": "Discovery Responses.pdf", "folder": "Discovery", "pages": "3-11", "page_count": 9}
MRI = [{"name": "MRI Report - Lumbar.pdf", "folder": "Medical/Imaging"}, {"name": "MRI Report.pdf", "folder": ""}]


def test_what_is_attached_names_each_file_and_its_pages() -> None:
    assert replies.attached_line([POLICE, ER]) == (
        "Attached: Police Report.pdf (6 pages); ER Records - Mercy.pdf (41 pages)."
    )
    assert replies.attached_line([CUT]) == "Attached: Discovery Responses.pdf, pages 3-11 (9 pages)."


def test_each_outcome_has_its_sentence_in_the_requests_own_words() -> None:
    lines = replies.reply_lines(
        [
            {"asked": "the police report", "outcome": "attached", "files": [POLICE], "to_requester_only": True},
            {"asked": "The MRI report", "outcome": "ambiguous", "candidates": MRI},
            {"asked": "The dashcam video", "outcome": "not_found"},
            {"asked": "the report on 24-200", "outcome": "other_matter"},
            {"asked": "the MRI notes", "outcome": "internal"},
            {"asked": "the chart", "outcome": "too_large", "refused": [{**ER, "why": "too_large"}]},
        ],
        [POLICE],
    )
    assert lines == [
        "Attached: Police Report.pdf (6 pages).",
        "More than one document could be The MRI report: MRI Report - Lumbar.pdf (Medical/Imaging); "
        "MRI Report.pdf. Reply with the one you want.",
        "Not found in the matter's file: The dashcam video.",
        "I send from one matter per request; ask again for the report on 24-200.",
        "Only internal papers in the matter's file match the MRI notes, so nothing was sent for it.",
        "ER Records - Mercy.pdf (Medical/Mercy) is too large to email whole; tell me which pages.",
        replies.OTHER_RECIPIENT,
    ]


def test_past_the_limits_nothing_is_said_attached_and_the_files_are_named() -> None:
    items = [{"asked": "all of it", "outcome": "over_limit", "over": "count", "files": [POLICE, ER]}]
    (line,) = replies.reply_lines(items, [])
    assert line.startswith("The documents asked for come to 2 files") and f"({limits.MAX_FILES} at most)" in line


def test_a_cut_too_long_names_the_contracts_own_page_limit() -> None:
    line = replies.cut_too_long_line({**CUT, "pages": "1-250"})
    assert f"more than {limits.MAX_EXTRACT_PAGES} pages" in line


def test_own_words_is_a_run_of_the_request_case_and_spacing_aside() -> None:
    assert asked.own_words("the  POLICE report", "Please send the police report today")
    assert not asked.own_words("police report please", "Please send the police report")
    assert not asked.own_words("", "anything")


def test_one_page_is_one_page_and_a_cut_says_its_range_once() -> None:
    one = {"name": "Note.pdf", "folder": "", "pages": "", "page_count": 1}
    named = {"name": "Responses pp. 2-3.pdf", "folder": "", "pages": "2-3", "page_count": 2}
    assert replies.attached_line([one, named]) == "Attached: Note.pdf (1 page); Responses pp. 2-3.pdf (2 pages)."


def test_a_file_the_preparation_refuses_and_any_unknown_reason_are_said_never_dropped() -> None:
    refused = [
        {"name": "Locked.pdf", "folder": "Medical", "why": "could_not"},
        {"name": "Odd.pdf", "folder": "", "why": "a reason added later"},
        {"name": "Bare.pdf", "folder": ""},
    ]
    lines = replies.item_lines({"asked": "x", "outcome": "not_attached", "refused": refused})
    assert lines == [
        "Locked.pdf (Medical) could not be attached from the matter's file.",
        "Odd.pdf could not be attached from the matter's file.",
        "Bare.pdf could not be attached from the matter's file.",
    ]


def test_the_over_limit_sentence_says_the_true_reason_never_a_false_count() -> None:
    files = [POLICE, ER, CUT, POLICE]
    size = replies.over_limit_line(files, "size")
    assert "too large together" in size and "at most)" in size and f"({limits.MAX_FILES} at most)" not in size
    assert "will not fit in the replies" in replies.over_limit_line(files, "replies")
    assert "will not fit in the replies" in replies.over_limit_line(files, "a reason added later")
    assert f"({limits.MAX_FILES} at most)" in replies.over_limit_line(files, "count")


def test_an_over_limit_item_still_says_each_files_own_refusal() -> None:
    item = {"asked": "x", "outcome": "over_limit", "over": "size", "files": [POLICE]}
    item["refused"] = [{"name": "Scene.jpg", "folder": "", "why": "not_pdf"}]
    lines = replies.reply_lines([item], [])
    assert lines[1] == "Scene.jpg is not a PDF, so it was not attached."


def test_a_combined_file_whose_pages_could_not_be_found_is_named() -> None:
    lines = replies.item_lines({"asked": "x", "outcome": "cannot_cut", "refused": [{**ER, "why": "cannot_cut"}]})
    assert lines == [
        "ER Records - Mercy.pdf (Medical/Mercy) could not be read to find the pages asked for; tell me which pages."
    ]
