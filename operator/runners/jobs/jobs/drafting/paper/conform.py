"""A first draft of a discovery set or a response put into the firm's own
habits, from the style profile the firm pinned for its type
(``paper_profiles``, learned at $0 by ``learn.py``).

Two steps, both pure code, neither ever raising into the job:

* :func:`draft` restyles the openings of the draft's definitions, and only
  them, to the firm's template: whether definitions are numbered
  (``definitions.numbered``), the quote marks around a defined term
  (``term_quote.mark``) and the side of the closing quote a single term's
  comma sits on (``term_quote.punct``). A field is conformed only where the
  template holds ONE value for it (the firm's papers agree). It changes marks
  and numbers, never a word: the word between two quoted terms and the verb
  after them are always as drafted ("A" and "B" mean may name two things, not
  a term and its plural). It never adds a mark the draft does not have: a
  comma already after a single term is moved or taken off, never put where
  there was none, because the profile measures that comma on every
  definition (a plural's first term, "X," as used herein, means) and none of
  those says a comma belongs before "means"; a period and a plural's commas
  stay as drafted.

  The section is found by what it holds, not by where a label is: from the
  Definitions title, the paragraphs up to the first definition opening carry
  no quote mark, then each paragraph is an opening ("X" means, numbered or
  not) or a continuation that does not start with a quote mark, until a
  heading, a bold title or a label line ("Request No. 1:", "RESPONSE TO
  REQUEST NUMBER 1:") ends it. Anything it cannot read for sure leaves the
  WHOLE section as drafted: a quote mark at the start of any other line in
  it or after it in the Definitions region, a quote mark before the first
  opening, two openings in one paragraph. Quote marks stay as drafted when
  the section quotes anything besides its terms (a mixed section otherwise);
  numbers are added or taken off only when every paragraph is an opening and
  the draft is all one way.

  A response's definitions may restate the served set's, which are the
  opponent's words: they are left as drafted when the served paper (the
  matter document the set was read from) quotes any of the same terms, or
  when the job holds no such paper for the set.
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
#: A paragraph that opens a definition: number, the term, an optional joining
#: word and second term (kept as drafted), then the verb.
_OPEN = re.compile(rf"(?:(\d+)(\.[ \t]+))?{_TERM}(?:([ \t]+)(and/or|and|or)([ \t]+){_TERM})?([ \t]+)(means|mean)\b")
#: A line that starts with a quote mark (after a number or a bold mark).
_QUOTE_LED = re.compile(r"(?m)^[ \t]*(?:\d+\.[ \t]+)?(?:\*\*|__)?[\"“”]")
_QUOTED = re.compile(r"[\"“”]")
#: What ends the section anywhere: a heading, a bold-only title, or a one-line
#: label naming a number ("Request No. 1:", "RESPONSE TO REQUEST NUMBER 1:").
_TITLE = re.compile(r"#|(\*\*|__)[^\n]*\1:?\s*\Z|(?i:[^\n]{0,60}\b(?:NOS?\.|NUMBER)[ \t]*\d[^\n]{0,20}\Z)")
#: What also ends it after the first opening: one short line ending in a colon
#: (before it, that line is the introduction).
_LABEL = re.compile(r"[^\n]{0,80}:\s*\Z")
_QUOTES = {"straight": ('"', '"'), "curly": ("“", "”")}
#: Each field the attorney notes may name, in the words they use. A plural's
#: form and joining word are not among them: two quoted terms may name two
#: things ("PLAINTIFF" and "DEFENDANT" mean), and a note would read them as one.
_SAID = {
    "definitions.numbered": "numbered definitions",
    "term_quote.mark": "quote marks around a defined term",
    "term_quote.punct": "comma after a defined term",
    "definitions.marker": "the Definitions title",
    "instructions.marker": "the Instructions title",
    "front.marker": "the opening section's title",
}
#: The one yes/no habit the notes name (numbered definitions), by what the draft has.
_YES_NO = {
    True: "this draft numbers its definitions; the firm's finished papers do not.",
    False: "this draft's definitions are not numbered; the firm's finished papers number them.",
}
#: Each value in the notes' words.
_WORDS: dict[str, str] = {
    "curly": "curly quotes",
    "straight": "straight quotes",
    "inside": "inside the closing quote",
    "outside": "outside the closing quote",
    "none": "none",
    "heading": "a heading",
    "bold": "bold",
    "caps": "capitals",
    "plain": "plain text",
}


class _Unsure(Exception):
    """The section holds something code cannot read for sure: leave it all."""


def _paragraphs(md: str, start: int, end: int) -> list[tuple[int, str]]:
    """Each non-blank paragraph of ``md[start:end]``, with its offset."""
    return [(start + m.start(), m.group().rstrip()) for m in re.finditer(r"\S(?:.|\n(?![ \t]*\n))*", md[start:end])]


def _section(md: str) -> tuple[list[tuple[int, re.Match[str]]], bool, bool]:
    """Each opening of the definitions section (its paragraph's offset and
    match on the paragraph), whether every paragraph of the section is one,
    and whether the section quotes anything besides its terms. ``_Unsure``
    when anything in it, or after it in the Definitions region, cannot be read
    for sure (the module docstring); no openings for no section."""
    from ..revise.propounded_define import defs_region

    span = defs_region(md)
    if span is None:
        return [], True, False
    rows: list[tuple[int, re.Match[str]]] = []
    every, ended, quotes = True, False, 0
    for at, p in _paragraphs(md, *span):
        if ended:
            if _QUOTE_LED.search(p):
                raise _Unsure("a quoted line after the definitions")
            continue
        m = _OPEN.match(p)
        if m is not None:
            if _QUOTE_LED.search(p, m.end()):
                raise _Unsure("two openings in one paragraph")
            rows.append((at, m))
            quotes += len(_QUOTED.findall(p, m.end()))
        elif _TITLE.match(p) or (rows and _LABEL.match(p)):
            ended = True
        elif not rows:
            if _QUOTED.search(p):
                raise _Unsure("a quote mark before the first definition")
            if re.match(r"\(?\d", p):  # numbered instructions first: the numbers are not only the definitions'
                every = False
        elif _QUOTE_LED.search(p):
            raise _Unsure("a quoted paragraph that is no definition opening")
        else:
            every = False  # a continuation
            quotes += len(_QUOTED.findall(p))
    return rows, every, quotes > 0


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
    curly = sum(1 for r in rows if r.group(4) == "“")
    return {
        "definitions.present": True,
        "definitions.numbered": any(r.group(1) for r in rows),
        "term_quote.mark": "curly" if curly * 2 > len(rows) else "straight",
    }


def _term(r: re.Match[str], g: int, quotes: tuple[str, str] | None, punct: str | None) -> str:
    """Term ``g`` (its first group) restyled: its quotes, and when ``punct``
    is given, the ONE comma the draft has after it moved inside or outside
    the closing quote, or taken off for ``none``. A term with no comma gets
    none, and a period (part of "U.S.") is never moved or taken off."""
    mark, q, word, inside, cq, outside, close = (r.group(g + i) or "" for i in range(7))
    if quotes:
        q, cq = quotes
    if punct is not None and (inside, outside) in ((",", ""), ("", ",")):
        inside, outside = {"inside": (",", ""), "outside": ("", ","), "none": ("", "")}[punct]
    return f"{mark}{q}{word}{inside}{cq}{outside}{close}"


def _restyle(r: re.Match[str], number: str, t: Template, numbered: bool | None, marks: bool) -> str:
    """One opening in the template's marks; its words and verb as drafted."""
    mark = _one(t, "term_quote.mark") if marks else None
    quotes = _QUOTES.get(str(mark)) if mark is not None else None
    punct = _one(t, "term_quote.punct")
    punct = str(punct) if punct in ("inside", "outside", "none") else None
    num = number if numbered is True else "" if numbered is False else (r.group(1) or "")
    head = f"{num}{(r.group(2) or '. ') if num else ''}"
    if not r.group(11):
        return f"{head}{_term(r, 3, quotes, punct)}{r.group(20)}{r.group(21)}"
    first, second = _term(r, 3, quotes, None), _term(r, 13, quotes, None)
    return f"{head}{first}{r.group(10)}{r.group(11)}{r.group(12)}{second}{r.group(20)}{r.group(21)}"


def _terms(rows: list[re.Match[str]]) -> set[str]:
    out = {" ".join(r.group(5).split()) for r in rows}
    return out | {" ".join(r.group(15).split()) for r in rows if r.group(15)}


def _quoted_in(served: str, terms: set[str]) -> bool:
    """Whether ``served`` quotes any of ``terms`` ("TERM" or “TERM,”)."""
    for term in terms:
        body = r"\s+".join(re.escape(w) for w in term.split())
        if re.search(rf"[\"“]\s*{body}[,.]?\s*[\"”]", served):  # " YOU " as a PDF may extract it
            return True
    return False


def draft(md: str, profile: StyleProfile, served: str | None = "") -> tuple[str, list[str]]:
    """The draft with its definitions' openings in the firm's habits, and a
    line per habit changed or left (for the job's log). ``served`` is the
    served paper a response answers, in full ("" for a set, which quotes
    nothing; None for a response whose paper the job does not hold).
    Unchanged when the draft has no definitions, no template fits, or a change
    is not sure (the module docstring)."""
    try:
        found, every, others = _section(md)
    except _Unsure as exc:
        return md, [f"firm style: {exc}; definitions left as drafted"]
    if not found:
        return md, []
    rows = [m for _at, m in found]
    if served is None or _quoted_in(served, _terms(rows)):
        return md, ["firm style: the served paper may define these terms; definitions left as drafted"]
    t = choose(profile, _draft_seen(rows))
    if t is None:
        return md, []
    want_num = _one(t, "definitions.numbered")
    numbered = None
    if every and want_num is True and not any(r.group(1) for r in rows):
        numbered = True
    elif every and want_num is False and all(r.group(1) for r in rows):
        numbered = False
    out, pos = [], 0
    for k, (at, r) in enumerate(found, 1):
        out += [md[pos:at], _restyle(r, str(k), t, numbered, not others)]
        pos = at + r.end()
    new = "".join(out) + md[pos:]
    if new == md:
        return md, []
    return new, [f"firm style (template {t.name}): {len(rows)} definition opening(s) put in the firm's habits"]


def rendered(path: Path, profile: StyleProfile | None) -> list[str]:
    """Each definitions habit and section title of the rendered file that
    still differs from the firm's template, as lines for the attorney notes.
    No profile, a file the reader cannot read, a profile value of an odd
    shape, or any other error, says nothing: a style note never fails the job
    it describes."""
    if profile is None:
        return []
    try:
        return _notes(path, profile)
    except Exception:  # noqa: BLE001 - a style note never fails the job it describes
        return []


def _notes(path: Path, profile: StyleProfile) -> list[str]:
    from . import blocks as blocks_mod, read as read_mod
    from .model import Unread

    paper = read_mod.read(blocks_mod.read_docx(path))
    if isinstance(paper, Unread):
        return []
    seen = measure(paper)
    # The comma is measured on single terms that have one: the profile's value
    # never says a comma belongs before "means" (the module docstring).
    seen["term_quote.punct"] = [
        (d.punct, d.ids[0]) for d in paper.definitions if d.plural_form == "none" and d.punct != "none"
    ]
    t = choose(profile, {k: v[0][0] for k, v in seen.items() if v})
    if t is None:
        return []
    out = []
    for name, said in _SAID.items():
        want = t.variants(name)
        bad = [v for v, _b in seen.get(name, []) if want and not _fits(t, name, v)]
        if not bad:
            continue
        if name == "definitions.numbered" and isinstance(bad[0], bool):
            out.append(f"Firm style, {said}: {_YES_NO[bad[0]]}")
        else:
            wants = " or ".join(_word(w) for w in want)
            out.append(f"Firm style, {said}: this draft has {_word(bad[0])}; the firm's finished papers have {wants}.")
    return out


def _word(v: Value) -> str:
    return _WORDS.get(v, v) if isinstance(v, str) else str(v)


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


def served_paper(run: Any, u: Any) -> str | None:
    """The full text of the served paper a response unit answers: the matter
    document its served set was read from (``ServedSet.source``, its text in
    the job's ``extracted.jsonl``), definitions and all. None when the unit
    answers no found set (a hand-named set has no source) or the text is not
    on disk."""
    from .. import served_docs
    from ..response_owned import served_of

    s = served_of(run, u)
    source = getattr(s, "source", "") if s is not None else ""
    if not source:
        return None
    doc = next((d for d in served_docs.docs(run.data) if d.id == source), None)
    return doc.text if doc is not None and doc.text.strip() else None


def at_render(run: Any, u: Any, doc: str) -> tuple[str, StyleProfile | None]:
    """``finish._render_unit``'s one call: the unit's draft in the firm's
    habits and the profile it was held to (for :func:`rendered`); with no
    profile pinned for its type, the draft unchanged and None. A response is
    held against its full served paper (:func:`served_paper`); any error
    leaves the draft as drafted."""
    style = for_unit(run.firm, run.cls, u.variant, run.log)
    if style is None:
        return doc, None
    try:
        served = served_paper(run, u) if run.cls == "discovery_response" else ""
        new, changed = draft(doc, style, served)
    except Exception as exc:  # noqa: BLE001 - the firm's habits never fail the job
        run.log(f"  firm style: not applied ({exc.__class__.__name__}); drafted as is")
        return doc, style
    for line in changed:
        run.log(f"  {line}")
    return new, style


__all__ = ["at_render", "choose", "draft", "for_unit", "profile_type", "rendered", "served_paper"]
