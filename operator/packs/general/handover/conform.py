"""``prove_conform``: proof that a restyled Word file changed formatting only (the hand-over design, section
3, "conform format").

The words revision's proof refuses every formatting change (``formatting_changed``), so a request such as
"not properly formatted, please make all appropriate corrections" needs its own proof. The agent restyles
the delivered file toward the firm's library examples and returns it; code then proves, reading both files
itself:

1. everything a reader is told is the same (kept.py ``kept``): the words in order, in every part, with field
   instructions and the numbers lists give; the tracked changes and comments; every link's target; every picture's
   and object's bytes; and every other part of the package that is no part of the look;
2. something a reader can see of the look changed (``look``);
3. the firm's format check passes on it after (``format_findings``, the pack's check against the firm's examples,
   passed in by the caller).

WHAT MAY CHANGE IS NOT LISTED (2026-12-16). The proof named the formatting a revision may touch, paragraph and run
properties, so one asking for narrower margins, table borders, column widths, a header's styling or a changed style
was refused every time. It now names what must not change, and the rest is look.

Any one failing refuses the file (:class:`Unconformed`); nothing is filed.

WHAT THE CHECK THOUGHT OF THE FILE BEFORE IS NOT ASKED (2026-12-16). It had to have failed, since the one request this
was written for was "not properly formatted". But the firm may ask for any look ("make the table text smaller") on a
file the check finds nothing wrong with, and that was refused every time. That the restyle was asked for is the
second reader's to judge, or the lead's, never the format check's.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Sequence

from packs.general.handover.kept import DOCUMENT, body_words, kept, look

#: Each thing a look-only change must keep (kept.py ``Kept``), in the order it is asked, and the refusal for it.
REFUSALS = (
    ("words", "words_moved", "a word, a field's instruction or a list's number is not as it was"),
    ("marks", "tracked_or_comment_changed", "a tracked change or a comment is not as it was"),
    ("links", "link_changed", "a link's target or place is not as it was"),
    ("images", "image_changed", "a picture or an object is not as it was"),
    ("others", "part_changed", "a part of the package that is not look is not as it was"),
)
MAX_PART_BYTES = 64 * 1024 * 1024


class Unconformed(ValueError):
    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def _parts(data: bytes) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if any(i.file_size > MAX_PART_BYTES for i in z.infolist()):
                raise Unconformed("unreadable", "a part is larger than is read")
            return {name: z.read(name) for name in z.namelist()}
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise Unconformed("unreadable", "not a Word file") from exc


def prove_conform(before: bytes, after: bytes, format_findings: Callable[[bytes], Sequence[str]]) -> None:
    """Refuses (Unconformed) unless ``after`` is ``before`` restyled and nothing else, and the firm's format check
    passes on it."""
    was, now = _parts(before), _parts(after)
    try:
        told, tells = kept(was), kept(now)
        same_look = look(was) == look(now)
    except (ValueError, RecursionError) as exc:
        raise Unconformed("unreadable", "a part is missing or is not XML code can read") from exc
    for what, code, why in REFUSALS:
        if getattr(told, what) != getattr(tells, what):
            raise Unconformed(code, why)
    if same_look:
        raise Unconformed("nothing_restyled", "a reader sees no change")
    left = list(format_findings(after))
    if left:
        raise Unconformed("format_still_fails", f"the firm's format check still finds {len(left)} difference(s)")


__all__ = ["DOCUMENT", "REFUSALS", "Unconformed", "body_words", "prove_conform"]
