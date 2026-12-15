"""A party's printed name as a part of a file name we make (PR #4611 review, 2026-12-13).

A set or a form is named for its party as the caption prints it. A caption can print characters no file name
may hold: "JOHN SMITH, individually and d/b/a SMITH TRUCKING" made the form's name a path, and taking its last
part filed "a SMITH TRUCKING.pdf". ``part`` is the one rule every set and form namer uses: a path separator
becomes a hyphen ("d-b-a"), every other character a filesystem or the practice system refuses (``: * ? " < > |``
and control characters) a space, spacing is collapsed and trailing dots and spaces are trimmed. Standard library
only; no party, matter or document is named here.
"""

from __future__ import annotations

import re

_SEPARATOR = re.compile(r"[\\/]+")
_REFUSED = re.compile(r'[:*?"<>|\x00-\x1f\x7f]+')


def part(text: str) -> str:
    """``text`` as a part of a file name: separators as hyphens, refused characters as spaces, spacing collapsed,
    trailing dots and spaces trimmed."""
    out = _REFUSED.sub(" ", _SEPARATOR.sub("-", str(text or "")))
    return " ".join(out.split()).strip(" .")


__all__ = ["part"]
