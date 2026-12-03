"""A change to a production document whose paired index file meets a firm
rule no code applies yet (``rules_uncoded``, an entry marked ``met_by:
index``): the stop before spend that excuses it (:func:`uncoded`), and the
check before filing that the change left every exhibit reference as it was
filed (:func:`index_kept`).

WHY (review, 2026-12-02). The excuse holds because the filed set already
meets the rule: its responses were delivered with that index. Three rounds of
reading the citations a change writes (a reader of letters, a list of refused
forms, then one accepted grammar) each let new forms file: "Exhibits A as well
as C", "Exhibt C", "the exhibit attached as C". So the change is not read for
citations at all. An excused change may not touch an exhibit reference: any
sentence it adds or changes that carries an exhibit-ish word or a stand-alone
capital letter stops the job, ``rule_uncoded``, nothing filed. A sentence the
change left as it was is not read: it was filed and delivered with that index.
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

#: Any word that may name an exhibit, spelled right or not ("Exhibit", "Exh.", "Exhibt").
EX_WORD = re.compile(r"(?i)\bex[a-z]*")
#: A stand-alone capital letter or pair: an exhibit letter written without its word.
CAPITAL = re.compile(r"(?<![A-Za-z])[A-Z]{1,2}(?![A-Za-z])")
_SPLIT = re.compile(r"[.;\n]")


def sentences(text: str) -> list[str]:
    """``text``'s sentences as a reader sees them: escapes and marks removed,
    split on periods, semicolons and line breaks."""
    t = re.sub(r"\\(.)", r"\1", text)
    return [x for x in (rs.plain(part) for part in _SPLIT.split(t)) if x]


def touches_exhibits(sentence: str) -> str:
    """Why ``sentence`` may name an exhibit ("" when it cannot): an exhibit-ish
    word, or a stand-alone capital other than its first word and "I"."""
    if EX_WORD.search(sentence):
        return "an exhibit word"
    first = re.match(r"\S+", sentence)
    for m in CAPITAL.finditer(sentence):
        if m.group(0) != "I" and not (first and m.start() == first.start()):
            return "a stand-alone capital letter"
    return ""


def problems(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Per response number: each response whose added or changed sentences
    touch an exhibit reference (``before``/``after``: number -> its text)."""
    out: list[str] = []
    for n, text in after.items():
        was = set(sentences(before.get(n, "")))
        why = sorted({w for x in sentences(text) if x not in was and (w := touches_exhibits(x))})
        if why:
            out.append(f"response {n} ({', '.join(why)} in a sentence the change wrote)")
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
    """A document :func:`uncoded` excused files only while the change left its
    exhibit references as filed (:func:`problems`); otherwise ``rule_uncoded``,
    nothing filed. No record of the change, or no single paired index file,
    stops the same way (fail-closed)."""
    met = run._json(RULE_MET) if (run.data / RULE_MET).is_file() else {}
    for key, rules in met.items():
        k = int(key)
        bad = _cite_problems(run, k)
        if not bad:
            continue
        reason = (
            f"{rules_uncoded.REASON}: the firm's rule(s) {rules} have no code yet, and the change to unit "
            f"{k:02d} touches its exhibit references: {'; '.join(bad)}; nothing was filed"
        )[:480]
        stop_note(run.job.job_dir, run.data, reason, served_shape=False)
        raise DraftingFailed(reason)


def _cite_problems(run: Any, k: int) -> list[str]:
    after = run._udir(k) / AFTER
    if not after.is_file() or len(_paired(run, k)) != 1:
        return ["code could not read the change (no record of it, or no single paired index file)"]
    was = rs.read((run._udir(k) / "base.md").read_text(encoding="utf-8"), run._hint(k))
    now = rs.read(after.read_text(encoding="utf-8"), run._hint(k))
    return problems(
        {r.number: was.text_of(r) for r in was.responses}, {r.number: now.text_of(r) for r in now.responses}
    )


__all__ = ["AFTER", "RULE_MET", "index_kept", "problems", "sentences", "touches_exhibits", "uncoded"]
