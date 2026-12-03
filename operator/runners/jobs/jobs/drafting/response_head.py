"""A discovery response's head, rendered by code from the firm's own form.

The head is everything above the paper's first section: the attorney block,
the "Attorneys for" line, the court lines, the caption, the title and the
identification block. The firm's form for it is the top of its response
skeleton, the lines above the first ``# `` heading, with each value a slot
``{{FILL: HEAD <name> | CODE}}`` (written as a FILL, so a seat on an image
without this code still reads a known marker kind: ``caption_stage._SLOT``)
and the title as the firm's "filed form" slot (``response_title.title_form``).

WHY (2026-12-02). Three rounds of editing the model's head with patterns
failed review: they left title fragments ("- GENERAL, SET ONE", "AND PRODUCTION
OF DOCUMENTS, SET ONE", "[SET TWO]"), an unclosed bold mark, two titles on a
re-run, and lost the text after the case number. The real failing shape was a
caption whose right cell was one line: case number, the draft's title and a
judge's line fused. No pattern over the model's words can be complete, so the
model's head is never edited, read for a value or kept:

* ``template``: the firm's head form, or None (a firm with no head slots: the
  draft's head stands and the attorney is told, ``response_title.NO_FORM_NOTE``);
* ``values``: every value from what the job already holds (``caption.json``,
  the served set made whole, the firm's authored attorney block, the title form);
* ``render``: the form filled; a line or row whose slots are all empty dropped;
  the bold marks and connecting words ("v.", "Case No.") are the form's own;
* ``strip``: where the model's head ends, by structure only;
* ``for_compose``: the skeleton the drafter sees, without the head.
"""

from __future__ import annotations

import re
from typing import Any

from . import firm_frame, response_title
from .sets import _ATTORNEYS_FOR, _plain

#: A head slot code fills.
SLOT = re.compile(r"`?\{\{FILL:\s*HEAD\s+([a-z_]+)\s*\|\s*CODE\s*\}\}`?")
_MARKER = re.compile(r"`?\{\{(.*?)\}\}`?", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_GUIDANCE = re.compile(r"(?i)^<!--\s*GUIDANCE\b")
_TABLE = re.compile(r"^\s*\|")
_SECTION = re.compile(r"^#{1,3} ")
#: The slots code knows. ``attorney_block`` is several lines and stands alone on its line.
NAMES = frozenset(
    {
        "attorney_block",
        "responding_party",
        "propounding_party",
        "court_name",
        "county",
        "plaintiffs",
        "plaintiff_role",
        "defendants",
        "defendant_role",
        "case_number",
        "set_number",
        "title",
    }
)
TITLE_SLOT = "{{FILL: HEAD title | CODE}}"
#: Values a head cannot print without: missing, the unit stops before spend.
REQUIRED = {
    "plaintiffs": "the plaintiffs or claimants",
    "defendants": "the defendants or respondents",
    "plaintiff_role": "the forum, a court or an arbitration (no paper says which, so no role word)",
    "defendant_role": "the forum, a court or an arbitration (no paper says which, so no role word)",
    "responding_party": "the responding party",
    "propounding_party": "the propounding party",
    "set_number": "the set number",
    "title": "the firm's title",
}
CASE_MISSING = "{{NOT IN RECORD: case number, not on the court's caption}}"
COMPOSE_NOTE = (
    "<!-- The attorney block, the court lines, the caption, the title and the identification block are "
    "written by code: start at the first heading below. -->"
)
DISCARDED = "head-discarded.md"


def _head_cut(lines: list[str]) -> int | None:
    """The index of the skeleton's first ``# `` heading outside a comment, or None."""
    inside = False
    for i, ln in enumerate(lines):
        if not inside and ln.startswith("# "):
            return i
        pos = 0
        while True:
            j = ln.find("-->" if inside else "<!--", pos)
            if j < 0:
                break
            pos, inside = j + (3 if inside else 4), not inside
    return None


def _tidy(lines: list[str]) -> list[str]:
    """Runs of blank lines as one; none at either end."""
    out: list[str] = []
    for ln in lines:
        if ln.strip() or (out and out[-1].strip()):
            out.append(ln if ln.strip() else "")
    while out and not out[-1].strip():
        out.pop()
    return out


def template(skeleton: str) -> list[str] | None:
    """The firm's head form: the skeleton's lines above its first ``# `` heading,
    comments removed, the title slot written as ``TITLE_SLOT``. None unless it
    carries a head slot and every marker in it is one code knows."""
    lines = (skeleton or "").splitlines()
    cut = _head_cut(lines)
    if cut is None:
        return None
    text = _COMMENT.sub("", "\n".join(lines[:cut]))
    slots = 0
    for m in _MARKER.finditer(text):
        s = SLOT.fullmatch(m.group(0))
        if s and s.group(1) in NAMES:
            slots += 1
        elif "filed form:" not in m.group(1) or response_title.title_form(m.group(0)) is None:
            return None
    if not slots:
        return None
    text = _MARKER.sub(lambda m: TITLE_SLOT if "filed form:" in m.group(1) else m.group(0), text)
    return _tidy(text.splitlines())


def _role(side: str, forum: int | None, count: int) -> str:
    if forum is None or not count:
        return ""
    word = response_title._SIDE_ROLE[side][forum]
    return word + ("s" if count > 1 else "")


def values(served: Any, cap: dict[str, Any] | None, block: list[str], form: str | None) -> dict[str, Any]:
    """Every head value from what the job holds: ``served`` made whole
    (``response_title.with_parties``), ``caption.json``, the firm's authored
    attorney block and its title form. Several parties a side print in caption
    order joined by "; " with the role word plural."""
    cap = cap or {}
    fields = cap.get("fields") or {}
    forum = response_title._forum(served, cap)
    names = {s: [n for n in response_title._caption_names(cap, s) if n] for s in ("plaintiffs", "defendants")}
    n = int(served.set_number or 0)
    return {
        "attorney_block": [str(x) for x in block or [] if str(x).strip()],
        "responding_party": " ".join(str(served.responding_party or "").split()),
        "propounding_party": " ".join(str(served.propounding_party or "").split()),
        "court_name": response_title._value(fields, "court_name"),
        "county": response_title._value(fields, "county"),
        "plaintiffs": "; ".join(names["plaintiffs"]),
        "plaintiff_role": _role("plaintiffs", forum, len(names["plaintiffs"])),
        "defendants": "; ".join(names["defendants"]),
        "defendant_role": _role("defendants", forum, len(names["defendants"])),
        "case_number": response_title._value(fields, "case_number") or CASE_MISSING,
        "set_number": response_title.set_words(n) if n > 0 else "",
        "title": (response_title.title(form, served) if form else None) or "",
    }


def lacks(tpl: list[str], vals: dict[str, Any]) -> list[str]:
    """What the form ``tpl`` prints that ``vals`` cannot give: [] when it renders whole."""
    used = {m.group(1) for ln in tpl for m in SLOT.finditer(ln)}
    side = {"plaintiff_role": "plaintiffs", "defendant_role": "defendants"}  # a side with no party names no role
    gone = [k for k in REQUIRED if k in used and not vals.get(k) and (k not in side or vals.get(side[k]))]
    return list(dict.fromkeys(REQUIRED[k] for k in gone))


def short(tpl: list[str], vals: dict[str, Any], court: bool) -> bool:
    """True when the form would print less than a draft's head does today: the
    firm's attorney block, or in a court case its court lines, are in the form
    and the job holds none, so ``render`` would drop the line. Such a unit keeps
    the draft's head with code's edits to it (``response_owned``)."""
    used = {m.group(1) for ln in tpl for m in SLOT.finditer(ln)}
    keys = ["attorney_block", *(["court_name", "county"] if court else [])]
    return any(k in used and not vals.get(k) for k in keys)


def render(tpl: list[str], vals: dict[str, Any]) -> list[str]:
    """The form ``tpl`` filled from ``vals``. A line or table row whose slots
    are all empty is dropped; the attorney block, alone on its line, is one
    line per block line."""
    out: list[str] = []
    for ln in tpl:
        names = SLOT.findall(ln)
        if not names:
            out.append(ln)
            continue
        if not any(vals.get(k) for k in names):
            continue
        if names == ["attorney_block"] and not SLOT.sub("", ln).strip():
            out += list(vals["attorney_block"])
            continue

        def one(m: re.Match[str]) -> str:
            v = vals.get(m.group(1))
            return ", ".join(v) if isinstance(v, list) else str(v or "")

        out.append(SLOT.sub(one, ln))
    return _tidy(out)


def first_item(lines: list[str], req: re.Pattern[str]) -> int:
    """The first section heading, restated-request label (``req``) or line that
    starts the closing ("Dated:", ``firm_frame.CLOSING_START``), else
    ``len(lines)``: a head is never looked for in or past the closing, whose
    "Attorneys for" line is the signature's."""
    for i, ln in enumerate(lines):
        if _SECTION.match(ln) or (not _TABLE.match(ln) and req.match(ln)):
            return i
        if firm_frame.CLOSING_START.match(ln.strip("*_ ")):
            return i
    return len(lines)


_CAPTION_ROW = re.compile(r"(?i)\bcase\s+no\b|\svs?\.\s")


def _head_tables(lines: list[str], end: int) -> set[int]:
    """The table rows above ``end`` in a table that carries a caption row
    ("Case No.", "v.") or an identification row: the head's own tables."""
    out: set[int] = set()
    i = 0
    while i < end:
        if not _TABLE.match(lines[i]):
            i += 1
            continue
        j = i
        while j < end and _TABLE.match(lines[j]):
            j += 1
        if any(_CAPTION_ROW.search(lines[k]) or firm_frame.ID_LINE.search(firm_frame.plain(lines[k]))
               for k in range(i, j)):  # fmt: skip
            out |= set(range(i, j))
        i = j
    return out


def _last_head_line(lines: list[str], end: int) -> int:
    """The last line above ``end`` that only a head carries: an identification
    or service line, a row of a caption or identification table, or the head's
    "Attorneys for" line (the first, when no caption or identification line
    comes before it) and the attorney block above it. A line between two of
    them (a court line, a title) is head; everything below the last is the
    body's: a preamble, a section heading or objection the model wrote in
    capitals, a table of its own, a sentence that starts "Attorneys for"
    (2026-12-03 review: the body's own "RESPONSES TO REQUESTS FOR PRODUCTION"
    heading, a preamble and whole bodies went with the head)."""
    tables = _head_tables(lines, end)

    def ident(i: int) -> bool:
        plain = firm_frame.plain(lines[i])
        return bool(firm_frame.ID_LINE.search(plain) or firm_frame.SERVED_LINE.match(plain))

    first_id = next((i for i in range(end) if i in tables or ident(i)), end)
    above = next((i for i in range(first_id) if _ATTORNEYS_FOR.match(_plain(lines[i]))), -1)
    last = -1
    for i in range(end):
        if lines[i].strip() and (i <= above or i in tables or ident(i)):
            last = i
    return last


def strip(lines: list[str], req: re.Pattern[str], floor: int = 0) -> tuple[list[str], list[str]]:
    """(the model's head, the rest): the head ends at the last line only a head
    carries above the first item (``first_item``, ``_last_head_line``), and at
    least at ``floor`` (a head code rendered). Everything below it stays as the
    model's, so no body line is discarded. No title wording is parsed."""
    end = first_item(lines, req)
    last = max(floor - 1, _last_head_line(lines, end))
    return lines[: last + 1], lines[last + 1 :]


def for_compose(skeleton: str) -> str:
    """The skeleton without its head, for the drafter: the head's comments kept
    (the skeleton's own instructions), its GUIDANCE comments and every head
    line removed, and one comment saying code writes the head."""
    lines = (skeleton or "").splitlines()
    cut = _head_cut(lines)
    if cut is None:
        return skeleton
    keep = [c for c in _COMMENT.findall("\n".join(lines[:cut])) if not _GUIDANCE.match(c)]
    return "\n\n".join([*keep, COMPOSE_NOTE, "\n".join(lines[cut:])]) + ("\n" if skeleton.endswith("\n") else "")


__all__ = [
    "CASE_MISSING",
    "COMPOSE_NOTE",
    "DISCARDED",
    "first_item",
    "for_compose",
    "lacks",
    "render",
    "strip",
    "template",
    "values",
]
