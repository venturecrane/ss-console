"""What the attorney is told of a handed-back revision beyond the lane's own
table (2026-12-01): the cautions the finisher's gate computed by code
(``accept.py``'s report), never a model's words.

Three lists, each present only when it has a line:

* every value the edits changed, old to new, by block, with the other blocks
  where the new value also appears and where the old value still appears;
* every word the revision brought in that may be a name and is found nowhere
  in the file (``facts.POSSIBLE``);
* every quotation shortened with an ellipsis, and the words each gap leaves out.

``handback.py`` keeps them in the hand-back record; the lane's revise notes
(``revise/notes.py``) render them under its "Across the brief". They were the
finisher's own notes until the finisher stopped filing (``notes.py``, removed).
"""

from __future__ import annotations

from typing import Any

from .facts import POSSIBLE

VALUES, UNFOUND, QUOTES = "Values changed", "Words not found in the file", "Quotations shortened"


def _cell(s: Any) -> str:
    return " ".join(str(s or "").replace("|", "/").split())


def _nums(v: dict[str, Any], key: str) -> list[str]:
    return [str(n) for n in v.get(key) or [] if isinstance(n, int) and not isinstance(n, bool)]


def _blocks(ns: list[str]) -> str:
    return f"block{'s' if len(ns) > 1 else ''} {', '.join(ns)}"


def _elsewhere(v: dict[str, Any]) -> list[str]:
    """``also``: the blocks stating the NEW value; ``old_also``: those still
    stating the OLD value once every edit is made."""
    out = []
    also, was = _nums(v, "also"), _nums(v, "old_also")
    if _cell(v.get("new")):
        out.append(
            f"The new value also appears in {_blocks(also)}." if also else "The new value appears in no other block."
        )
    if _cell(v.get("old")) and was:
        out.append(f"The old value still appears in {_blocks(was)}.")
    return out


def value_lines(report: dict[str, Any]) -> list[str]:
    out = []
    for v in report.get("values") or []:
        if not isinstance(v, dict) or v.get("kind") == POSSIBLE:
            continue
        where = []
        if v.get("from_email"):
            where.append("the value is in your email")
        if v.get("quoted_from"):
            where.append(f"the edit cites {_cell(v['quoted_from'])}")
        cites = f" ({'; '.join(where)})" if where else ""
        rest = " ".join(_elsewhere(v))
        now = f'is now "{_cell(v.get("new"))}"' if _cell(v.get("new")) else "is removed"
        out.append(f'Block {v.get("block")}: "{_cell(v.get("old"))}" {now}{cites}.{" " + rest if rest else ""}')
    return out


def unfound_lines(report: dict[str, Any]) -> list[str]:
    return [
        f'Block {v.get("block")}: "{_cell(v.get("new"))}"'
        for v in report.get("values") or []
        if isinstance(v, dict) and v.get("kind") == POSSIBLE and _cell(v.get("new"))
    ]


def quote_lines(report: dict[str, Any]) -> list[str]:
    out = []
    for q in report.get("quotes") or []:
        if not isinstance(q, dict):
            continue
        gaps = "; ".join(f'"{_cell(g)}"' for g in q.get("omits") or [])
        where = str(q.get("found_in") or "")
        src = f" (from {_cell(where.split(':', 1)[-1])})" if where else ""
        out.append(f'"{_cell(q.get("quote"))}"{src} leaves out: {gaps}')
    return out


def sections(report: dict[str, Any]) -> list[dict[str, Any]]:
    """``[{"heading", "lines"}]`` in the notes' order, each with at least one line."""
    got = [(VALUES, value_lines(report)), (UNFOUND, unfound_lines(report)), (QUOTES, quote_lines(report))]
    return [{"heading": h, "lines": lines} for h, lines in got if lines]


def valid(got: Any) -> list[tuple[str, list[str]]]:
    """Kept sections read back: (heading, lines) of the well-formed ones."""
    out = []
    for s in got if isinstance(got, list) else []:
        if isinstance(s, dict) and isinstance(s.get("heading"), str) and isinstance(s.get("lines"), list):
            lines = [str(x) for x in s["lines"] if isinstance(x, str) and x.strip()]
            if lines:
                out.append((s["heading"], lines))
    return out


__all__ = ["QUOTES", "UNFOUND", "VALUES", "quote_lines", "sections", "unfound_lines", "valid", "value_lines"]
