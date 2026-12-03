"""A first draft of a discovery set or a response put into the firm's own
habits, from the style profile the firm pinned for its type
(``paper_profiles``, learned at $0 by ``learn.py``).

Two steps, both pure code, neither ever raising into the job:

* :func:`draft` rewrites the openings of the draft's definitions, and only
  them, to the firm's template: whether definitions are numbered
  (``definitions.numbered``), the quote marks around a defined term
  (``term_quote.mark``), where the comma after a single term sits
  (``term_quote.punct``; the reader measures it on a plural's first term,
  where a draft's comma after the plural reads as none, so a plural's comma
  is left as drafted and never noted) and the word joining a term and its plural ("X" or "XS" means, "X" and
  "XS" mean: ``plural_join``, the verb agreeing). A field is conformed only
  where the template holds ONE value for it (the firm's papers agree), and
  numbering only where the draft is all one way. No other word, number or
  line of the draft changes: a definition's text, the requests, their
  numbers, the titles and the attachments are as drafted. The plural form
  ("X(S)" against "X" or "XS") is never rewritten, because the body's uses of
  the term are written in the same form and changing them is changing words.
* :func:`rendered` reads the rendered Word file with the paper reader and
  says, for the attorney notes, each definitions habit and section title that
  still differs from the template. It never holds the job.

The template is the one the draft fits on the profile's core fields
(``profile.CORE``), else the one most of the firm's papers follow, among
those agreeing on whether definitions are present at all.

The job calls both only for a unit whose type the firm pinned a profile for
(``finish._render_unit`` through :func:`for_unit`); with none pinned neither
runs, so the draft is byte for byte what it was.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .profile import CORE, StyleProfile, Template, Value, measure

#: One quoted defined term: its bold mark, quote, words, punctuation inside the
#: closing quote, closing quote, punctuation after it, closing bold mark.
_TERM = r"(\*\*|__)?([\"“])([A-Z][A-Z0-9&'./() -]*[A-Z0-9)])([,.]?)([\"”])(,?)(\*\*|__)?"
#: A definition's opening: indent, number, the term, an optional join and
#: second (plural) term, then the verb. Offsets are into the definitions body.
_OPEN = re.compile(
    rf"(?m)^([ \t]*)(?:(\d+)(\.[ \t]+))?{_TERM}(?:([ \t]+)(and/or|and|or)([ \t]+){_TERM})?([ \t]+)(means|mean)\b"
)
_QUOTES = {"straight": ('"', '"'), "curly": ("“", "”")}
#: Each field the attorney notes may name, in the words they use.
_SAID = {
    "definitions.numbered": "numbered definitions",
    "term_quote.mark": "quote marks around a defined term",
    "term_quote.punct": "comma after a defined term",
    "plural_form": "a defined term's plural",
    "plural_join": "the word joining a defined term and its plural",
    "definitions.marker": "the Definitions title",
    "instructions.marker": "the Instructions title",
    "front.marker": "the opening section's title",
}
#: Each value in the notes' words.
_WORDS: dict[object, str] = {
    True: "yes",
    False: "no",
    "curly": "curly quotes",
    "straight": "straight quotes",
    "inside": "inside the closing quote",
    "outside": "outside the closing quote",
    "none": "none",
    "or": '"X" or "XS"',
    "paren": '"X(S)"',
    "heading": "a heading",
    "bold": "bold",
    "caps": "capitals",
    "plain": "plain text",
}


def _region(md: str) -> tuple[int, int] | None:
    from ..revise.propounded_define import defs_region

    return defs_region(md)


def _openings(md: str) -> tuple[int, int, list[re.Match[str]]] | None:
    span = _region(md)
    if span is None:
        return None
    return span[0], span[1], list(_OPEN.finditer(md, span[0], span[1]))


def _one(t: Template, name: str) -> Value | None:
    v = t.variants(name)
    return v[0] if len(v) == 1 else None


def _fits(t: Template, name: str, got: Value) -> bool:
    want = t.variants(name)
    return not want or any(got == w and type(got) is type(w) for w in want)


def choose(profile: StyleProfile, seen: dict[str, Value]) -> Template | None:
    """The template the draft is held to: among those agreeing on whether
    definitions are present, one it fits on every core field it shows, else
    the one most of the firm's papers follow (the profile's order on a tie)."""
    agree = [
        t
        for t in profile.templates
        if "definitions.present" not in seen or _fits(t, "definitions.present", seen["definitions.present"])
    ]
    core = [t for t in agree if all(_fits(t, n, seen[n]) for n in CORE if n in seen)]
    pool = core or agree
    return max(pool, key=lambda t: t.documents) if pool else None


def _draft_seen(rows: list[re.Match[str]]) -> dict[str, Value]:
    if not rows:
        return {"definitions.present": False}
    curly = sum(1 for r in rows if r.group(5) == "“")
    return {
        "definitions.present": True,
        "definitions.numbered": any(r.group(2) for r in rows),
        "term_quote.mark": "curly" if curly * 2 > len(rows) else "straight",
    }


def _term(r: re.Match[str], g: int, quotes: tuple[str, str] | None, punct: str | None) -> str:
    """Term ``g`` (its first group) rewritten: its quotes, and when ``punct``
    is given, the comma inside, outside or after none of the closing quote."""
    mark, q, word, inside, cq, outside, close = (r.group(g + i) or "" for i in range(7))
    if quotes:
        q, cq = quotes
    if punct is not None:
        char = inside or outside
        if punct == "inside":
            inside, outside = char or ",", ""
        elif punct == "outside":
            inside, outside = "", ","
        elif punct == "none":
            inside = outside = ""
    return f"{mark}{q}{word}{inside}{cq}{outside}{close}"


def _rewrite(r: re.Match[str], number: str, t: Template, numbered: bool | None) -> str:
    mark = _one(t, "term_quote.mark")
    quotes = _QUOTES.get(str(mark)) if mark is not None else None
    punct = _one(t, "term_quote.punct")
    punct = str(punct) if punct in ("inside", "outside", "none") else None
    plural = bool(r.group(12))
    num = r.group(2) or ""
    if numbered is True:
        num = number
    elif numbered is False:
        num = ""
    head = f"{r.group(1)}{num}{(r.group(3) or '. ') if num else ''}"
    verb = r.group(22)
    if not plural:
        return f"{head}{_term(r, 4, quotes, punct)}{r.group(21)}{verb}"
    join = r.group(12)  # a plural's comma is left as drafted (the module docstring)
    want = _one(t, "plural_join")
    if want in ("and", "or", "and/or") and want != join:
        join = str(want)
        verb = "mean" if join == "and" else "means"
    first = _term(r, 4, quotes, None)
    second = _term(r, 14, quotes, None)
    return f"{head}{first}{r.group(11)}{join}{r.group(13)}{second}{r.group(21)}{verb}"


def draft(md: str, profile: StyleProfile) -> tuple[str, list[str]]:
    """The draft with its definitions' openings in the firm's habits, and a
    line per habit changed (for the job's log). Unchanged when the draft has
    no definitions or no template fits."""
    got = _openings(md)
    if got is None or not got[2]:
        return md, []
    rows = got[2]
    t = choose(profile, _draft_seen(rows))
    if t is None:
        return md, []
    want_num = _one(t, "definitions.numbered")
    all_num, none_num = all(r.group(2) for r in rows), not any(r.group(2) for r in rows)
    numbered = True if want_num is True and none_num else False if want_num is False and all_num else None
    out, at = [], 0
    for k, r in enumerate(rows, 1):
        out += [md[at : r.start()], _rewrite(r, str(k), t, numbered)]
        at = r.end()
    new = "".join(out) + md[at:]
    if new == md:
        return md, []
    return new, [f"firm style (template {t.name}): {len(rows)} definition opening(s) put in the firm's habits"]


def rendered(path: Path, profile: StyleProfile | None) -> list[str]:
    """Each definitions habit and section title of the rendered file that
    still differs from the firm's template, as lines for the attorney notes.
    No profile, a file the reader cannot read, or any error, says nothing."""
    if profile is None:
        return []
    try:
        from . import blocks as blocks_mod, read as read_mod
        from .model import Unread

        paper = read_mod.read(blocks_mod.read_docx(path))
        if isinstance(paper, Unread):
            return []
        seen = measure(paper)
        # The comma is measured on single terms only (the module docstring).
        seen["term_quote.punct"] = [(d.punct, d.ids[0]) for d in paper.definitions if d.plural_form == "none"]
    except Exception:  # noqa: BLE001 - a style note never fails the job it describes
        return []
    flat = {k: v[0][0] for k, v in seen.items() if v}
    t = choose(profile, flat)
    if t is None:
        return []
    out = []
    for name, said in _SAID.items():
        want = t.variants(name)
        bad = [v for v, _b in seen.get(name, []) if want and not _fits(t, name, v)]
        if bad:
            wants = " or ".join(_word(w) for w in want)
            out.append(f"Firm style, {said}: this draft has {_word(bad[0])}; the firm's finished papers have {wants}.")
    return out


def _word(v: Value) -> str:
    if isinstance(v, bool):
        return _WORDS[v]
    return _WORDS.get(v, str(v))


def profile_type(cls: str, variant: str | None) -> str | None:
    """The profile type a unit of ``cls`` drafts: the set's own type for a set
    sent out, ``responses_to_<type>`` for a response; None for anything else."""
    if not variant:
        return None
    if cls == "discovery_set":
        return variant
    if cls == "discovery_response":
        return f"responses_to_{variant}"
    return None


def for_unit(firm: Any, cls: str, variant: str | None, log: Callable[[str], None]) -> StyleProfile | None:
    """The profile ``firm`` pinned for this unit's type, or None: none pinned,
    or one that does not read (logged; the draft goes out as drafted)."""
    from .. import paper_profiles

    kind = profile_type(cls, variant)
    data = getattr(firm, "data", None) or {}
    if kind is None or not (data.get(paper_profiles.KEY) or {}).get(kind):
        return None
    path = paper_profiles.path_for(firm.root, data, kind)
    if path is None:
        return None
    try:
        return StyleProfile.load(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log(f"  firm style: the {kind} profile does not read ({exc.__class__.__name__}); drafted as is")
        return None


def at_render(run: Any, u: Any, doc: str) -> tuple[str, StyleProfile | None]:
    """``finish._render_unit``'s one call: the unit's draft in the firm's
    habits and the profile it was held to (for :func:`rendered`); with no
    profile pinned for its type, the draft unchanged and None."""
    style = for_unit(run.firm, run.cls, u.variant, run.log)
    if style is None:
        return doc, None
    doc, changed = draft(doc, style)
    for line in changed:
        run.log(f"  {line}")
    return doc, style


__all__ = ["at_render", "choose", "draft", "for_unit", "profile_type", "rendered"]
