"""The request planner's safety lines (records_contract.order): code checks an agent's read; it decides no case.

Each row is an answer an agent could return. A correct one passes; a wrong quote, a dropped defendant, our own
client covered, or a stated number that is not the count each fails its check. Invented names throughout.
"""

from __future__ import annotations


import pytest

from records_contract import order


# -- (e) set types, the cap, and the agent's own doubt ---------------------------------------------------------


def test_the_reply_words_carry_no_dash():
    assert not any("—" in s or "–" in s for s in order.REASONS.values())


def test_a_delivery_records_reply_lines_are_only_ones_reply_lines_can_write():
    """The seat relays a planned task's reply lines (tasks/drafting/deliver_by_smd.py): only the fixed words."""
    good = ["This covers: 1. ALPHA EXAMPLE CORP; 2. GAMMA EXAMPLE DISTRICT.",
            f"Not covered: BETA EXAMPLE LLC, because {order.REASONS['dismissed']}."]  # fmt: skip
    assert order.checked_reply_lines(good) == good
    for bad in (
        [],
        good[1:],  # no "This covers" first
        [good[0], "Not covered: BETA EXAMPLE LLC, because we felt like it."],  # a reason not on the list
        [good[0], "Please call us about the other defendants."],  # free words
        [good[0] + "\nDear counsel"],  # a line break smuggled in
        "This covers: 1. ALPHA EXAMPLE CORP.",  # not a list
    ):
        with pytest.raises(ValueError):
            order.checked_reply_lines(bad)
