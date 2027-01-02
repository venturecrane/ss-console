"""A message's own words, its quoted history dropped.

``thread_recent`` (what this mailbox already said in a thread) and
``drafting_usage_verbs`` (an approval's own words) read through it.
"""

from __future__ import annotations

import re

_QUOTE_START = re.compile(
    r"^(?:On .{4,200}wrote:\s*$|-{2,}\s*Original Message\s*-{2,}|_{10,}\s*$|From: .+\s*$)", re.IGNORECASE
)


def strip_quoted(text: str) -> str:
    """The message's own words: quoted lines and the quoted history dropped."""
    kept: list[str] = []
    for line in (text or "").split("\n"):
        if _QUOTE_START.match(line.strip()) and kept:
            break
        if not line.lstrip().startswith(">"):
            kept.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


__all__ = ["strip_quoted"]
