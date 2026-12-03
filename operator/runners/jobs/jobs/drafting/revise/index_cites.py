"""A change to a production document whose paired index file meets a firm
rule no code applies yet (``rules_uncoded``, an entry marked ``met_by:
index``): the stop before spend that excuses it (:func:`uncoded`), and the
check before filing that the filed set still meets the rule (:func:`index_kept`),
reading every exhibit its responses cite fail-closed (:func:`scan`).

WHY (review, 2026-12-02). ``index_fix.letters`` reads "Exhibit B" and "Exhibits
A and C" to move index lines; it was never meant as a gate, and "Exhibits A-C",
"exhibit C", "EXHIBIT C" and "Exhibit 3" filed past the check that used it. A
second reader that listed the forms it refused missed five more ("Exhibit
**C**", "Exhibits A and/or C", "Exhibit No. 3", "Exh. C", "Exhibit Twelve"),
so this one is a whitelist: every occurrence of the cue must read as the one
accepted citation (:func:`scan`), or the job stops. ``index_fix.letters`` is
left as it is.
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

#: Every word that may begin a citation: "Exhibit(s)", "Exh(s).", "Ex(s).", any case.
_CUE = re.compile(r"(?i)\bex(?:h(?:ibit)?)?s?\b\.?")
#: The same word glued to what it cites ("ExhibitC"), which ``_CUE`` cannot see.
_GLUED = re.compile(r"(?i:\bexhibit)(?=[A-RT-Z0-9]|S[A-Z0-9])")
#: The ONE accepted citation, read right after the cue: a space, then capital
#: letters or single-letter ranges, joined by ", " / " and " / " or " (and ", and").
_L = r"[A-Z]{1,2}"
_ITEM = rf"(?:[A-Z](?:-|\u2013| through )[A-Z]|{_L})"
_GRAMMAR = re.compile(rf" ({_ITEM}(?:(?:, (?:and |or )?| and | or ){_ITEM})*)")
#: What may follow an accepted citation: the end, closing punctuation not
#: run on into a sub-exhibit ("A.1"), or a lower-case word that is not a joiner
#: ("Exhibit A at page 2", "Exhibit A, which").
_JOINERS = r"(?:and|or|nor|through|thru|to)"
_AFTER = re.compile(rf"$|[.;:)](?![A-Za-z0-9])|,? (?!{_JOINERS}\b)[a-z]+\b(?![/\-\u2013])")
#: Lower-case words after the cue that make it prose, not a citation (closed list).
_EXEMPT = re.compile(r" (?:thereto|attached|list|index|parte|hereto)\b")
_RANGE = re.compile(r"([A-Z])(?:-|\u2013| through )([A-Z])")


def _letters(cited: str) -> set[str] | None:
    """The letters an accepted citation names; None for a range written backwards."""
    out: set[str] = set()
    for item in re.split(r", (?:and |or )?| and | or ", cited):
        m = _RANGE.fullmatch(item)
        if m and m.group(1) >= m.group(2):
            return None
        out |= {chr(c) for c in range(ord(m.group(1)), ord(m.group(2)) + 1)} if m else {item}
    return out


def scan(text: str) -> tuple[set[str], list[str]]:
    """(the letters ``text`` cites, each citation outside the one accepted form).

    A WHITELIST (review, 2026-12-02, second round): every occurrence of the cue
    must read as the one grammar, or it is named and the job stops; only a cue
    followed by a word of the closed prose list (``_EXEMPT``) is passed over."""
    t = plain_text(text)
    letters: set[str] = set()
    bad: list[str] = [m.group(0) + t[m.end() : m.end() + 12] for m in _GLUED.finditer(t)]
    for cue in _CUE.finditer(t):
        at = cue.end()
        if _EXEMPT.match(t, at):
            continue
        m = _GRAMMAR.match(t, at)
        got = _letters(m.group(1)) if m and _AFTER.match(t, m.end()) else None
        if got is None:
            bad.append(t[cue.start() : at + 16].strip())
        else:
            letters |= got
    return letters, bad


def plain_text(text: str) -> str:
    """The words as a reader sees them: no markdown marks, no escapes."""
    return rs.plain(re.sub(r"\\(.)", r"\1", text))


def problems(texts: list[str], listed: set[str]) -> list[str]:
    """What the cited exhibits get wrong against an index listing ``listed``:
    each letter it does not list, and each citation outside the accepted form."""
    cited: set[str] = set()
    out: list[str] = []
    for t in texts:
        got, bad = scan(t)
        cited |= got
        out += [f"{b!r} (not an accepted citation)" for b in bad if f"{b!r} (not an accepted citation)" not in out]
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
