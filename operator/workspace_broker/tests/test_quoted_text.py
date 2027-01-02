"""workspace_broker/quoted_text.py: a message's own words."""

from __future__ import annotations

import pytest

from workspace_broker.quoted_text import strip_quoted


@pytest.mark.parametrize(
    "text",
    [
        "Yes.\n\nOn Mon, Jan 5, Lee wrote:\n> hi\n> there",
        "Yes.\n\n-----Original Message-----\nFrom: Lee\nhi",
        "Yes.\n\n____________________\nFrom: Lee\nhi",
        "Yes.\nFrom: Lee <lee@example.test>\nSent: Monday\nhi",
        "> hi\nYes.",
    ],
)
def test_quoted_history_is_dropped(text: str) -> None:
    assert strip_quoted(text) == "Yes."


def test_a_message_that_opens_with_a_quote_mark_is_not_emptied() -> None:
    assert strip_quoted("From: the desk of Lee\nYes.") == "From: the desk of Lee\nYes."
    assert strip_quoted("") == ""
