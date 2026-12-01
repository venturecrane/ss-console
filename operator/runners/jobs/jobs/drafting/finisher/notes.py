"""The attorney notes of a finished revision, written by code from the gate's
report alone (``accept.py``): no model words.

Three visible layers, so the attorney can see everything that changed without
comparing documents:

* V1, his email line by line, in order: each "Edited (blocks N, ...)",
  "No change: <the reason given>" or "Not treated as a request";
* V2, every value that changed, old to new, by block, with the other blocks
  where the new value also appears and where the old value still appears
  once every edit is made; every quotation shortened with an ellipsis, with
  the words each gap leaves out; every word in capitals or opening a
  sentence that may be a name and is found nowhere in the file, under "Words
  not found in the file";
* V3, every paragraph added (after which block, by its first words) and
  removed (which block, by its first words).

What the notes never say: that code verified a fact, or that a request was
met. Code checked that every part no edit named is unchanged; whether an edit
does what he asked is his to read, and the notes list it so he can.

Held to the notes' wording rules (``drafting/wording.py``), like the revise
lane's own (``revise/notes.py``).
"""

from __future__ import annotations

from typing import Any

from .. import wording
from ..outcome import DraftingFailed
from .facts import POSSIBLE

#: What the gate checked across the brief, as the notes state it.
ACROSS = (
    "Every part of the brief no edit named is unchanged, word for word.",
    "Each new value is listed below with where else it appears.",
)
EDITED, NONE, NOT_ASKED = "edited", "none", "not_asked"


def _cell(s: Any) -> str:
    return " ".join(str(s or "").replace("|", "/").split())


def _blocks(ns: Any) -> str:
    got = [str(n) for n in ns or [] if isinstance(n, int) and not isinstance(n, bool)]
    if not got:
        return ""
    return f" (block{'s' if len(got) > 1 else ''} {', '.join(got)})"


def _line_rows(report: dict[str, Any]) -> list[tuple[str, str]]:
    """(the email's line, what was done) in email order. ``lines`` is the gate's
    report; a report without it falls back to its ``asks``."""
    lines = report.get("lines")
    if isinstance(lines, list) and lines:
        out = []
        for ln in lines:
            if not isinstance(ln, dict):
                continue
            st = ln.get("status")
            if st == EDITED:
                done = f"Edited{_blocks(ln.get('blocks'))}"
            elif st == NONE:
                done = f"No change: {ln.get('none') or 'no reason was given'}"
            else:
                done = "Not treated as a request"
            out.append((str(ln.get("text") or ""), done))
        return out
    out = []
    for a in report.get("asks") or []:
        if isinstance(a, dict):
            done = "Edited" if a.get("edited") else f"No change: {a.get('none') or 'no reason was given'}"
            out.append((str(a.get("text") or ""), done))
    return out


def _value_lines(report: dict[str, Any]) -> list[str]:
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


def _nums(v: dict[str, Any], key: str) -> list[str]:
    return [str(n) for n in v.get(key) or [] if isinstance(n, int) and not isinstance(n, bool)]


def _elsewhere(v: dict[str, Any]) -> list[str]:
    """Where else the values appear: ``also`` holds the blocks stating the NEW
    value, ``old_also`` those still stating the OLD value once every edit is
    made (round 5: the notes called ``also`` the old value's blocks)."""
    out = []
    also, was = _nums(v, "also"), _nums(v, "old_also")
    if _cell(v.get("new")):
        out.append(
            f"The new value also appears in block{'s' if len(also) > 1 else ''} {', '.join(also)}."
            if also
            else "The new value appears in no other block."
        )
    if _cell(v.get("old")) and was:
        out.append(f"The old value still appears in block{'s' if len(was) > 1 else ''} {', '.join(was)}.")
    return out


def _unfound_lines(report: dict[str, Any]) -> list[str]:
    """Each word the revision brought in that may be a name and is found
    nowhere in the file (``facts.POSSIBLE``), by block."""
    out = []
    for v in report.get("values") or []:
        if isinstance(v, dict) and v.get("kind") == POSSIBLE and _cell(v.get("new")):
            out.append(f'Block {v.get("block")}: "{_cell(v.get("new"))}"')
    return out


def _quote_lines(report: dict[str, Any]) -> list[str]:
    """Each quotation shortened with an ellipsis, and the words it leaves out."""
    out = []
    for q in report.get("quotes") or []:
        if not isinstance(q, dict):
            continue
        gaps = "; ".join(f'"{_cell(g)}"' for g in q.get("omits") or [])
        where = str(q.get("found_in") or "")
        src = f" (from {_cell(where.split(':', 1)[-1])})" if where else ""
        out.append(f'"{_cell(q.get("quote"))}"{src} leaves out: {gaps}')
    return out


def _first(x: Any) -> str:
    return _cell(x.get("first_words") if isinstance(x, dict) else x)


def _structure_lines(report: dict[str, Any]) -> list[str]:
    out = []
    ins, dels = report.get("inserted"), report.get("deleted")
    for x in ins if isinstance(ins, list) else []:
        after = x.get("after") if isinstance(x, dict) else None
        place = f"after block {after}" if after else "a new paragraph"
        out.append(f'Added {place}, beginning: "{_first(x)}"')
    if isinstance(dels, list):
        for x in dels:
            block = x.get("block") if isinstance(x, dict) else None
            out.append(f'Removed {"block " + str(block) if block else "a paragraph"}, which began: "{_first(x)}"')
    else:
        out += [f'Removed a paragraph, which began: "{_cell(w)}"' for w in report.get("deleted_first_words") or []]
    return out


def write(*, title: str, job_tail: str, requester: str, report: dict[str, Any], prior_notes: str) -> str:
    """The notes' markdown. Raises ``DraftingFailed`` (``notes_unclean``) when
    they break the notes' wording rules (the email's own lines included)."""
    lines = [
        f"# Revision of the filed {title} (Operator {job_tail})",
        "",
        f"Requested by {requester}. The brief and these notes are filed as new versions of the same files; the "
        "earlier versions stay in each file's version history.",
        "",
        "## Your email, line by line",
        "",
        "| # | Your line | What was done |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {i} | {_cell(text)} | {_cell(done)} |" for i, (text, done) in enumerate(_line_rows(report), 1)]
    lines += ["", "## Across the brief", "", *(f"- {a}" for a in ACROSS)]
    values = _value_lines(report)
    lines += ["", "## Values changed", ""]
    lines += [f"- {v}" for v in values] if values else ["- No value was changed."]
    unfound = _unfound_lines(report)
    if unfound:
        lines += ["", "## Words not found in the file", "", *(f"- {u}" for u in unfound)]
    quotes = _quote_lines(report)
    if quotes:
        lines += ["", "## Quotations shortened", "", *(f"- {q}" for q in quotes)]
    structure = _structure_lines(report)
    if structure:
        lines += ["", "## Paragraphs added and removed", "", *(f"- {s}" for s in structure)]
    if prior_notes.strip():
        lines += ["", "## Notes from the filed draft", "", prior_notes.strip()]
    md = "\n".join(lines) + "\n"
    problems = wording.notes_findings(md)
    if problems:
        raise DraftingFailed(
            f"notes_unclean: the revision notes carry {len(problems)} problem(s): " + wording.summary(md)
        )
    return md


__all__ = ["ACROSS", "write"]
