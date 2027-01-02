"""A discovery paper's FRAME in the firm's own words: what comes between its
identification block and its first numbered item (the preliminary statement,
the general objections, a set's definitions and instructions), and what comes
after its last item (the Dated line, the signature block, the verification).

WHY (2026-11-24). A firm's discovery responses read the same in every matter
outside their answers: the same preliminary statement, the same general
objections, the same verification. A styles file gave the draft the firm's
fonts and paper only, and the model wrote those blocks fresh in its own words.
Now the library file SMD stocks from one of the firm's own filed papers
(``library_setup/frame_make.py``) carries the frame, blanked: each paragraph is
the firm's fixed words with marked places where its case facts were. This
module finds where a paper's frame sits and states the format the made file
carries it in.

THE FORMAT, in the styles file's body (the renderer clears the body before it
writes, so these paragraphs never print themselves):

* ``[[frame.set_type.<set type>]]``: the kind of set the source paper was;
* ``[[frame.<front|closing>.<n>]]`` or ``[[frame.<front|closing>.<n>.head]]``
  starts each paragraph; a long paragraph is several body paragraphs with the
  same lead mark, joined in order with nothing between them (each body
  paragraph keeps its own spaces), so no fixed string passes the root writer's
  limit of 300 characters;
* value marks: ``[[v.responding_party]]`` and ``[[v.propounding_party]]`` (the
  identification block's whole value, "Plaintiff JANE DOE"),
  ``[[v.responding_name]]`` and ``[[v.propounding_name]]`` (the name alone),
  ``[[v.set_number]]``, ``[[v.date]]`` (the Dated or Executed line),
  ``[[v.signer]]`` (the attorney who signs).

No model call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .paper.target import head as item_head, plain

KINDS = ("discovery_response", "discovery_set")
FRONT, CLOSING = "front", "closing"
VALUE = re.compile(r"\[\[v\.([a-z_]+)\]\]")
#: The identification block's lines: "PROPOUNDING PARTY: ...", "SET NO.: ONE".
#: Anchored at the line's start, a party line with its colon: prose that names
#: "the responding party" is never an identification line.
ID_LINE = re.compile(
    r"(?i)^[\s|]*(?:(PROPOUNDING|RESPONDING)\s+PARTY\s*:|SET\s+(?:NO\.?|NUMBER)\s*:?)\s*\|?\s*([^|\n]*)"
)
#: A line naming when the set was served: part of the identification block.
SERVED_LINE = re.compile(r"(?i)^\W*(?:date\s+(?:of\s+)?served|served\s+on|date\s+of\s+service)\s*:")
#: Where a paper's closing starts (``paper/target.py`` ``_CLOSING`` without
#: service). "Date: December 2" too: no word boundary follows the colon.
CLOSING_START = re.compile(r"^(?:DATED\b|DATE:|RESPECTFULLY\b|VERIFICATION\b)", re.I)
#: Where it ends: the proof of service and a set's declaration for additional
#: discovery are the task's own attachments (``render._declare`` fills the firm's
#: authored declaration form with this set's count), so neither is frame: the
#: firm's filed declaration tells its own case (2026-11-25, real papers).
SERVICE = re.compile(
    r"^(PROOF OF SERVICE|DECLARATION OF SERVICE|DECLARATION FOR ADDITIONAL DISCOVERY|DECLARATION\b.{0,80}?20(?:30|33)\.050)",
    re.I,
)
_ROLE = re.compile(
    r"(?i)^(?:\s*(?:plaintiffs?|defendants?|cross[- ](?:complainants?|defendants?)|petitioners?|respondents?|claimants?)"
    r"\s*(?:and|,)?\s*)+"
)


def name_of(value: str) -> str:
    """The party's name alone: an identification value without its role words."""
    return _ROLE.sub("", value or "").strip(" ,;:")


def identification(lines: list[str]) -> tuple[dict[str, str], int]:
    """(the identification block's values, the index of its last line, or -1)."""
    out: dict[str, str] = {}
    last = -1
    for i, line in enumerate(lines):
        m = ID_LINE.search(plain(line))
        if not m:
            continue
        value = " ".join(m.group(2).split()).strip(" *_")
        if not value:
            continue
        key = f"{m.group(1).lower()}_party" if m.group(1) else "set_number"
        out.setdefault(key, value)
        last = i
    # A served-date line right after the block is the block's (2026-11-25: a
    # response's front refused its "Date Served:" line as a case fact).
    for j in range(last + 1, min(last + 4, len(lines))) if last >= 0 else ():
        if SERVED_LINE.match(plain(lines[j])):
            last = j
        elif plain(lines[j]):
            break
    for role in ("responding", "propounding"):
        if f"{role}_party" in out:
            out[f"{role}_name"] = name_of(out[f"{role}_party"])
    return out, last


@dataclass(frozen=True)
class Regions:
    """Where a paper's frame sits, by line index: ``front`` [start, end) and
    ``closing`` [start, end); an empty range when the paper has none."""

    id_end: int
    front: tuple[int, int]
    closing: tuple[int, int]
    set_type: str = ""


def regions(lines: list[str]) -> Regions | None:
    """The frame's places in a paper read as lines; None when it has no
    identification block or no numbered item."""
    _values, id_end = identification(lines)
    if id_end < 0:
        return None
    heads = [(i, h) for i, ln in enumerate(lines) if i > id_end for h in [item_head(plain(ln))] if h is not None]
    if not heads:
        return None
    first, last = heads[0][0], heads[-1][0]
    start = next((i for i in range(last + 1, len(lines)) if CLOSING_START.match(plain(lines[i]))), len(lines))
    end = next((i for i in range(last + 1, len(lines)) if SERVICE.match(plain(lines[i]))), len(lines))
    start = min(start, end)  # a Dated line inside an attachment is not the paper's closing
    return Regions(id_end, (id_end + 1, first), (start, end), heads[0][1][1])


__all__ = ["CLOSING", "FRONT", "KINDS", "regions"]
