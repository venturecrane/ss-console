"""A change to a production document whose paired index file meets a firm
rule no code applies yet (``rules_uncoded``, an entry marked ``met_by:
index``): the stop before spend that excuses it (:func:`uncoded`), and the
check before filing that the filed set still meets the rule (:func:`index_kept`),
reading every exhibit its responses cite fail-closed (:func:`scan`).

WHY (review, 2026-12-02). ``index_fix.letters`` reads "Exhibit B" and "Exhibits
A and C" to move index lines; it was never meant as a gate, and "Exhibits A-C",
"exhibit C", "EXHIBIT C" and "Exhibit 3" all filed past the check that used it.
This scan is the gate's own: any case, "Ex." and "Exs." too, ranges expanded
("A-C", "A–C", "A through C"), and a citation it cannot read as a letter (a
number, a quoted or bracketed letter, a blank) is named as unreadable, so the
job stops rather than files. ``index_fix.letters`` is left as it is.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

from .. import rules_uncoded
from ..outcome import DraftingFailed
from ..served import stop_note
from . import responses as rs

#: Unit -> the uncoded rules its paired index file meets (:func:`uncoded`).
RULE_MET = "rule-met-by-index.json"
#: A unit's whole text after the change, as it is filed (``book_run.render``).
AFTER = "after.md"

#: "Exhibit", "Exhibits", "Ex.", "Exs.", any case, then the cited items.
_CUE = re.compile(r"(?i)\bex(?:hibit)?s?\.?\s+")
#: One cited item: a word, a number, or a quoted or bracketed thing (blanks too).
_ITEM = re.compile(r"""\s*(?:["'“‘\[(][^"'”’\])]{0,20}["'”’\])]|_+|[A-Za-z0-9]+)""")
#: Between two items of one citation.
_JOIN = re.compile(r"(?i)\s*(?:,\s*(?:and\s+|or\s+)?|\s(?:and|or|&)\s+|&\s*|\s*[-–—]\s*|\s+(?:through|thru)\s+)")
_RANGE = re.compile(r"(?i)^\s*(?:[-–—]|through|thru)\s*$")
_LETTER = re.compile(r"(?i)^([a-z])\1?$")
_NUMBER_WORDS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"}


def _letter(item: str) -> str | None:
    """The item as an index letter: one letter, or one letter doubled ("AA"),
    any case; an all-capital pair is read as a letter too (and so unlisted)."""
    if _LETTER.match(item) or (len(item) == 2 and item.isalpha() and item.isupper()):
        return item.upper()
    return None


def _plain_word(item: str) -> bool:
    """A lower-case word: prose after the cue ("ex parte", "exhibits no sign"), not a citation."""
    return item.isalpha() and not item.isupper() and len(item) > 1 and item.lower() not in _NUMBER_WORDS


def scan(text: str) -> tuple[set[str], list[str]]:
    """(the letters ``text`` cites, the citations it cannot read as letters)."""
    letters: set[str] = set()
    unreadable: list[str] = []
    for cue in _CUE.finditer(text):
        pos, prev, joined = cue.end(), None, None
        while True:
            m = _ITEM.match(text, pos)
            if not m:
                break
            item = m.group(0).strip()
            if not _LETTER.match(item) and _plain_word(item):
                break  # prose, never a citation (or the end of one: "Exhibit A and the records")
            got = _letter(item)
            if got is None:
                unreadable.append(f"{cue.group(0).strip()} {item}")
            elif prev is not None and joined is not None and _RANGE.match(joined):
                if len(prev) == 1 and len(got) == 1 and prev <= got:
                    letters |= {chr(c) for c in range(ord(prev), ord(got) + 1)}
                else:
                    unreadable.append(f"{cue.group(0).strip()} {prev}{joined}{got}")
            else:
                letters.add(got)
            prev, pos = got, m.end()
            j = _JOIN.match(text, pos)
            if not j:
                break
            joined, pos = j.group(0), j.end()
            again = _CUE.match(text, pos)  # "Exhibit A and Exhibit B"
            if again:
                pos = again.end()
    return letters, unreadable


def problems(texts: list[str], listed: set[str]) -> list[str]:
    """What the cited exhibits get wrong against an index listing ``listed``:
    each letter it does not list, and each citation that is not a letter."""
    cited: set[str] = set()
    out: list[str] = []
    for t in texts:
        got, bad = scan(t)
        cited |= got
        out += [f"{b} (not a letter)" for b in bad if f"{b} (not a letter)" not in out]
    out += [f"Exhibit {x} (not in the index)" for x in sorted(cited - listed, key=lambda x: (len(x), x))]
    return out


def _planned(run: Any, ks: list[int]) -> SimpleNamespace:
    """The units ``ks`` as ``rules_uncoded`` reads a planned set."""
    types = [str(run._ujson(k, "base.json").get("set_type") or "") for k in ks]
    return SimpleNamespace(data=run.data, firm=run.firm, units=lambda: [SimpleNamespace(variant=t) for t in types])


def _paired(run: Any, k: int) -> list[int]:
    """The index files paired with unit ``k``."""
    bases = [run._ujson(j, "base.json") or {} for j in range(len(run.units))]
    return [j for j, b in enumerate(bases) if b.get("index") and b.get("paired") == k]


def uncoded(run: Any) -> None:
    """A document in scope carrying a firm rule no code applies yet stops the
    change before anything is paid, as a first draft stops
    (``rules_uncoded.before_spend``). The same ending, ``rule_uncoded``: SMD
    finishes it, the firm is told nothing new.

    Except a production document whose filed set already carries its index of
    exhibits as a paired file (2026-12-02: two changes to a production set
    stopped although neither touched an exhibit): a listed rule marked
    ``met_by: index`` is met by what was filed, so its change goes on, and
    :func:`index_kept` stops it before filing if the filed set would no longer
    meet it. A listed rule without ``met_by`` still stops it."""
    scoped = run._scoped()
    met = [k for k in scoped if _paired(run, k)]
    try:
        rules_uncoded.before_spend(_planned(run, [k for k in scoped if k not in met]))
        if met:  # a rule no paired index meets stops these as it stops any other
            rules_uncoded.before_spend(_planned(run, met), unmet=True)
    except DraftingFailed as exc:
        stop_note(run.job.job_dir, run.data, str(exc), served_shape=False)
        raise
    excused = {str(k): rules_uncoded.hits(_planned(run, [k]), "index") for k in met}
    run._write(RULE_MET, {k: rules_uncoded.named(h) for k, h in excused.items() if h})


def index_kept(run: Any) -> None:
    """A document :func:`uncoded` excused files only while the filed set still
    meets the rule: EVERY exhibit its responses cite after the change, not only
    the ones the change added, read fail-closed (:func:`scan`) against the
    paired index file that excused it (never the document's own index
    section). An unlisted letter or a citation that is not a letter ends
    ``rule_uncoded``, nothing filed; a set already wrong goes to SMD as before."""
    met = run._json(RULE_MET) if (run.data / RULE_MET).is_file() else {}
    for key, rules in met.items():
        k = int(key)
        bad = _cite_problems(run, k)
        if not bad:
            continue
        reason = (
            f"{rules_uncoded.REASON}: the firm's rule(s) {rules} have no code yet, and unit {k:02d} after the "
            f"change cites {'; '.join(bad)}; nothing was filed"
        )[:480]
        stop_note(run.job.job_dir, run.data, reason, served_shape=False)
        raise DraftingFailed(reason)


def _cite_problems(run: Any, k: int) -> list[str]:
    after, idx = run._udir(k) / AFTER, _paired(run, k)
    if not after.is_file() or len(idx) != 1:
        return ["exhibits code could not read (no record of the change, or no single paired index file)"]
    index = rs.read((run._udir(idx[0]) / "base.md").read_text(encoding="utf-8")).index
    listed = {e.letter for e in index.exhibits} if index is not None else set()
    doc = rs.read(after.read_text(encoding="utf-8"), run._hint(k))
    return problems([doc.text_of(r) for r in doc.responses], listed)


__all__ = ["AFTER", "RULE_MET", "index_kept", "problems", "scan", "uncoded"]
