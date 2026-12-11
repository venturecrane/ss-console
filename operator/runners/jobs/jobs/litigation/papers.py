"""The matter's papers as the first, cached block of every pass (2026-12-11).

Before this the three passes over one matter shared nothing: each began with
its own role's instructions (and today's date), and the matter's document texts
came after them, so verify paid full price for the papers read had just cached.
Now every pass sends, in this order:

1. the same tool list (``tools_for``: the four read tools and BOTH finishing
   tools, read's and the checks'; tools come first in what the API caches);
2. the papers block, byte-identical in read, verify and audit
   (``split``: the DOCUMENT TEXTS part of ``read.file_list``), cache-marked;
3. the pass's own instructions, with today's date on their last line.

The read marks the papers for an HOUR when verify runs on the same model, since
the verify pass starts only after every matter's read (the passes run stage by
stage); a 5-minute mark would lapse first. The ledger prices the hour's write at
its own rate (``ledger.usage_dict``'s ``cache_write_1h``). Audit, on its own
model, can share nothing with read and marks the block for its own loop only.

The audit's limits (2026-12-11): its stage name carries the lane's prefix, so
the doorway's per-stage defaults never reached it (``llm.EFFORT_DEFAULTS`` is
keyed ``audit``); it sends ``AUDIT_EFFORT`` and ``AUDIT_MAX_TOKENS`` itself.
"""

from __future__ import annotations

from typing import Any

#: Where a listing's papers start: everything from here on is the papers block.
MARK = "\n\nDOCUMENT TEXTS ("
INTRO = (
    "THE MATTER'S PAPERS (the same for every pass over this matter; the instructions for this pass follow them).\n\n"
)
FIVE_MINUTES = {"type": "ephemeral"}
ONE_HOUR = {"type": "ephemeral", "ttl": "1h"}
#: The audit's effort: medium is what claude-opus-5-5 ran at by default, now said.
AUDIT_EFFORT = "medium"
#: The audit records verdicts, not a result: well under the 16,000 a read may need.
AUDIT_MAX_TOKENS = 12000


def split(listing: str) -> tuple[str, str]:
    """``(the file list, the papers block)``; no papers when nothing was shown."""
    at = listing.find(MARK)
    if at < 0:
        return listing, ""
    return listing[:at], listing[at + 2 :]


def mark_for(role: str, firm: Any) -> dict[str, str]:
    """An hour for the read when the verify reads on its model; else 5 minutes."""
    if role == "read" and firm.model("verify") == firm.model("read"):
        return dict(ONE_HOUR)
    return dict(FIVE_MINUTES)


def system(papers: str, instructions: str, mark: dict[str, str]) -> Any:
    """The system prompt: the papers block first and marked, then the pass's
    instructions (the doorway marks the last block for the pass's own loop)."""
    if not papers:
        return instructions
    return [
        {"type": "text", "text": INTRO + papers, "cache_control": mark},
        {"type": "text", "text": instructions},
    ]


def tools_for(result_tool: dict[str, Any], verdicts_tool: dict[str, Any]) -> list[dict[str, Any]]:
    from .tools import TOOLS

    return [*TOOLS, result_tool, verdicts_tool]
