"""A draft never carries another client's names out of the firm's example it
was written from (2026-12-04).

WHY. A first draft is shown one of the firm's finished documents of its kind
(``compose.Drafter.exemplars``: a Document Library example, or the firm file's
exemplar path). That document is another matter's paper: its parties, its
injuries, its answers. The prompt says to take its format and voice only, but
nothing checked the draft, so a name from client A could reach client B's
filed draft.

THE CHECK, in code, after the drafting gate passes and before anything is
filed (``finish._gate_run``, ``evidence_lane._gate``). No model decides it.

1. The example's proper words: each word of three letters or more that the
   example prints capitalised (``Alder``, ``BROOK``).
2. Dropped: a word the texts ever print in lower case (an ordinary word, such
   as ``Request`` or ``Property``); a word on the short shared list
   (:data:`SHARED`: months, days, states, Doe defendants, legal shorthand); a
   word inside a case citation in the example or the draft (``Smith v. Jones
   (2001) 25 Cal.4th 1``: an authority, which the firm cites in every matter);
   and every word THIS matter's own texts carry in any case: the record and its
   digest, the request, the caption and its parties, the firm's file (its
   attorneys, staff and letterhead), the house style, skeleton, prompts and
   wording rules.
3. What is left is a name only the example could have given. Any of those in
   the draft (its body or its notes) stops the unit before filing:
   ``gate_refused``, failed, SMD alerted, the firm told nothing. The words are
   kept in :data:`FOUND` beside the unit for SMD, never in the reason, which
   travels to alerts: they are another client's.

A unit whose compose showed no example is untouched: nothing is read beyond
its example list and nothing is written.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from .outcome import DraftingFailed

#: The unit's record of a stop, beside the unit (never written when nothing is found).
FOUND = "example-names.json"
CODE = "gate_refused"

_WORD = re.compile(r"[A-Za-z]+")
_ROMAN = re.compile(r"(?i)^[ivxlcdm]+$")
#: A case name's "v." and, on the same line soon after it, a year in
#: parentheses or a reporter volume: an authority, never a party.
_V = re.compile(r"\bv(?:s)?\.\s")
_CITED = re.compile(
    r"\(\d{4}\)|\b\d+\s+(?:Cal|F|U\.\s?S|S\.\s?Ct|L\.\s?Ed|P|A|N\.\s?E|N\.\s?W|S\.\s?E|S\.\s?W|So|Ariz|Nev)\b"
)
_CITE_REACH = 160
_NAME_REACH = 80

_MONTHS = "january february march april may june july august september october november december"
_DAYS = "monday tuesday wednesday thursday friday saturday sunday"
_STATES = (
    "alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho "
    "illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi "
    "missouri montana nebraska nevada hampshire jersey mexico york carolina dakota ohio oklahoma oregon "
    "pennsylvania rhode tennessee texas utah vermont virginia washington wisconsin wyoming columbia"
)
_LEGAL = (
    "doe does roe roes esq llp llc inc corp ltd cal app supp rptr civ proc evid code caci baji ccp rfa rfp rfpd "
    "srog srogs frog frogs rfas usa america american united states superior supreme federal district county "
    "plaintiff plaintiffs defendant defendants cross complainant complainants respondent petitioner appellant "
    "the and for not none any all per via ibid supra infra dated see signed respectfully submitted sincerely "
    "attorney attorneys counsel court law office offices firm esquire honorable judge dept department case"
)
#: The short shared list: words no matter owns.
SHARED = frozenset(" ".join((_MONTHS, _DAYS, _STATES, _LEGAL)).split())


def _cited_words(text: str) -> set[str]:
    """Every word, casefolded, inside a case citation in ``text``: the words
    before "v." on its line (up to :data:`_NAME_REACH` characters) and those
    after it up to the year or reporter."""
    out: set[str] = set()
    for m in _V.finditer(text):
        line_end = text.find("\n", m.end())
        after = text[m.end() : min(m.end() + _CITE_REACH, line_end if line_end != -1 else len(text))]
        c = _CITED.search(after)
        if c is None:
            continue
        line_start = text.rfind("\n", 0, m.start()) + 1
        before = text[max(line_start, m.start() - _NAME_REACH) : m.start()]
        out |= {w.casefold() for w in _WORD.findall(before + " " + after[: c.start()])}
    return out


def _lower_words(texts: Iterable[str]) -> set[str]:
    return {w for t in texts for w in _WORD.findall(t) if w.islower()}


def _all_words(texts: Iterable[str]) -> set[str]:
    return {w.casefold() for t in texts for w in _WORD.findall(t)}


def carried(examples: list[str], draft: str, ours: list[str]) -> list[str]:
    """The example-only names ``draft`` carries, sorted, casefolded.

    ``examples``: the example texts the compose showed. ``ours``: every text of
    THIS matter and firm the model was given besides the examples (record,
    digest, request, caption, firm file, house style, skeleton, prompts)."""
    if not examples:
        return []
    proper = {w.casefold() for t in examples for w in _WORD.findall(t) if len(w) >= 3 and w[0].isupper()}
    if not proper:
        return []
    common = _lower_words([*examples, draft, *ours])
    gone = SHARED | common | _all_words(ours) | _cited_words(draft) | set().union(*map(_cited_words, examples))
    names = {w for w in proper - gone if not _ROMAN.match(w)}
    if not names:
        return []
    return sorted(names & _all_words([draft]))


def _ours(run: Any, u: Any, d: Any) -> list[str]:
    """This matter's and firm's texts the model was given, besides the examples."""
    system = d.compose_system()
    ex = d.exemplars()
    if ex:
        system = system.replace(ex, "")
    cap = Path(run.data) / "caption.json"
    texts = [
        system,
        d.context,
        run._digest_text(),
        run._corpus_text(),
        cap.read_text(encoding="utf-8") if cap.is_file() else "",
        json.dumps(run.firm.data, default=str),
        u.label or "",
        u.party or "",
    ]
    return [t for t in texts if t]


def _writer(run: Any, u: Any) -> Any:
    """The unit's writer as its compose built it (``finish.writer``): its
    examples (the kept library choice, else the firm file's paths) and its
    context, without a response's code regions."""
    from .finish import writer

    context = ([u.instruction] if u.instruction else []) + run._shared(u) + run._context()
    return writer(run, u.data, u.key, u.variant, context, 1)


def check(run: Any, u: Any, md: str) -> None:
    """Stop the unit (``gate_refused``) when its gated draft ``md`` carries a
    name only its example could have given. A unit shown no example: nothing."""
    d = _writer(run, u)
    examples = [t for _label, t in d.example_texts()]
    if not examples:
        return
    found = carried(examples, md, _ours(run, u, d))
    if not found:
        return
    path = Path(u.data) / FOUND
    tmp = path.with_name(f".{FOUND}.tmp")
    tmp.write_text(json.dumps({"unit": u.key, "names": found}, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    run.log(f"  {u.label or 'the document'}: {len(found)} name(s) only the firm's example carries; stopped")
    raise DraftingFailed(
        f"{CODE}: the draft carries {len(found)} name(s) found only in the firm's example it was written from, "
        f"none of them this matter's ({FOUND} beside the unit); nothing filed"
    )


__all__ = ["CODE", "FOUND", "SHARED", "carried", "check"]
