"""A paragraph of a visit's entry that an earlier paragraph of the same visit already holds, removed. $0, code.

A copy of the old route's ``drop_repeats`` (``runners/jobs/jobs/stages/assemble_visits.py``), unchanged in what
it does; the old route ran it on every visit's written entry before the page check, so the entry the firm saw
never stated one paragraph twice. ``runners/jobs/tests/test_chron_repeats_parity.py`` runs both on the same
made-up entries until the old route is removed.

A paragraph is dropped only when every sentence of it, citations aside, is held by ONE earlier paragraph of the
same visit (``cut.contained.holds``: every word and number, in runs of the same order), so nothing new is ever
dropped; a sentence too short to test is never held. A heading every paragraph under which went goes with
them; when the first heading left is not the first one, line 2 names it. A later fragment (a later part of a
large visit) left with no paragraph is emptied.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.chronology import entry_parts as EP
from packs.law_ca.chronology.cut import contained as CT
from packs.law_ca.chronology.facts.numbers import CITES

_CITED = CITES  # the one citation pattern (facts/numbers.py)
_CITE_END = re.compile(_CITED.pattern + r"\.?\s*$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(])")


def _held(para: str, earlier: list[CT.Facts]) -> bool:
    """Every sentence of `para` is held by one earlier paragraph."""
    body = _CITED.sub(" ", para).strip()
    parts = [x for x in _SENTENCE.split(body) if x.strip()]
    return bool(parts) and all(any(CT.holds(CT.facts(0, x), [q]) for q in earlier) for x in parts)


def _heading(line: str) -> bool:
    """A heading line: short, uncited, no closing stop."""
    return not _CITED.search(line) and len(line) < 60 and line[:1].isupper() and not line.endswith((".", ",", ";"))


def spans(lines: list[str]) -> list[tuple[int | None, list[int]]]:
    """(heading line or None, [line indices]) of each cited paragraph below the two header lines."""
    out: list[tuple[int | None, list[int]]] = []
    head: int | None = None
    buf: list[int] = []
    for i in range(2, len(lines)):
        ln = lines[i].strip()
        if not ln:
            continue
        if not buf and _heading(ln):
            head = i
            continue
        buf.append(i)
        if _CITE_END.search(ln):
            out.append((head, buf))
            buf = []
    return out


def _tidy(lines: list[str]) -> str:
    out: list[str] = []
    for ln in lines:
        if ln.strip() or (out and out[-1].strip()):
            out.append(ln)
    return "\n".join(out).strip()


def _gone(lines: list[str], earlier: list[CT.Facts]) -> tuple[list[tuple[int | None, list[int]]], set[int]]:
    paras = spans(lines)
    gone: set[int] = set()
    for _, idx in paras:
        text = " ".join(lines[i].strip() for i in idx)
        if _held(text, earlier):
            gone.update(idx)
        else:
            earlier.append(CT.facts(0, _CITED.sub(" ", text)))
    return paras, gone


def drop_repeats(frags: list[dict[str, Any]]) -> int:
    """Each paragraph of a visit's fragments (``{"text"}``, in order) that an earlier paragraph of the visit
    already holds, removed in place (the module's rules). The count removed."""
    earlier: list[CT.Facts] = []
    n = 0
    for k, e in enumerate(frags):
        lines = e["text"].splitlines()
        paras, gone = _gone(lines, earlier)
        if not gone:
            continue
        n += sum(1 for _, idx in paras if idx[0] in gone)
        heads = {h for h, _ in paras if h is not None}
        gone |= {h for h in heads if all(idx[0] in gone for hh, idx in paras if hh == h)}
        left = [(h, idx) for h, idx in paras if idx[0] not in gone]
        if left and left[0][0] is not None and "|" in lines[1]:  # line 2 names the first heading left
            lines[1] = f"{lines[1].rsplit('|', 1)[0].rstrip()} | {lines[left[0][0]].strip()}"
            gone.add(left[0][0])
        e["text"] = "" if k and not left else _tidy([ln for i, ln in enumerate(lines) if i not in gone])
    return n


def parts_without_repeats(parts: EP.Parts) -> tuple[EP.Parts, int]:
    """An entry's parts (``entry_parts``) with each paragraph an earlier one holds removed (the module's rules),
    and how many were. A heading every paragraph of which went goes with them. The paragraphs and headings are
    code's own, so nothing is told apart by its look (a short line, a citation at its end)."""
    earlier: list[CT.Facts] = []
    n = 0
    sections = []
    for sec in parts.sections:
        kept = []
        for para in sec.paras:
            body = para.bare()
            parts_of = [x for x in _SENTENCE.split(body.strip()) if x.strip()]
            if parts_of and all(any(CT.holds(CT.facts(0, x), [q]) for q in earlier) for x in parts_of):
                n += 1
                continue
            earlier.append(CT.facts(0, body))
            kept.append(para)
        if kept:
            sections.append(EP.Section(sec.heading, kept, sec.block))
    return EP.Parts(parts.date, parts.facility, sections, parts.head), n


def entry_without_repeats(text: str) -> tuple[str, int]:
    """One entry with its repeated paragraphs removed, and how many were."""
    frag = {"text": text}
    n = drop_repeats([frag])
    return frag["text"], n
