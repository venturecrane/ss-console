"""What a firm's letters agree on: the lines each repeats over the date.

A line over the date of a letter with no header letterhead is not classified
by its own shape alone. A line most such letters carry is the firm's typed
letterhead; a line only some carry is a legend ("Confidential Settlement
Communication"), never the letterhead. ``letter.agree`` counts the firm's
letters into an ``Agreed``; ``letter.letterhead_lines`` decides by it.

``Agreed()`` (no letters) is a single letter read on its own: shape alone.
Texts are kept folded (case and spacing), never shown: only counts leave.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The fewest letters with no header letterhead that can tell a letterhead from a legend.
FIXED_LETTERS = 2


def fold(text: str) -> str:
    """A line's text with case and spacing folded."""
    return " ".join(text.split()).lower()


@dataclass(frozen=True)
class Agreed:
    """``letters``: how many letters were counted. ``plain``: how many had
    no letterhead of their own in the page-one header or a table opening the
    body; ``above``: how many of those carry each folded line over the date."""

    letters: int = 0
    plain: int = 0
    above: dict[str, int] = field(default_factory=dict)

    def is_letterhead(self, text: str) -> bool | None:
        """Over the date of a letter with no header letterhead: True when at
        least half of such letters carry the line (the firm's typed
        letterhead), False when only some do (a legend), None with too few
        such letters to tell."""
        if self.plain < FIXED_LETTERS:
            return None
        return 2 * self.above.get(fold(text), 0) >= self.plain


__all__ = ["FIXED_LETTERS", "Agreed", "fold"]
