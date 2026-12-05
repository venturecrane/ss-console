"""The fact-list writer's write: one visit's entry from its merged rows, never
from its pages. Paid through the `ask` it is given; $0 itself.

WRITE. One request (``prompts/visit-write-system.md``) gets the rows and the
word ceiling (``facts_check.ceiling``: ``levers.visit_words_per_row`` words a
row) and returns paragraphs, each under a heading of the firm's menu and
naming the rows it states. Code writes the date and facility lines and every
citation, from the pages of the rows each paragraph names, so a citation can
only name a page a row was read from. Over ``SPLIT_AT`` rows the rows are cut
by heading group (``GROUPS``) into separate requests over disjoint rows, and
the paragraphs are joined in menu order.

LENGTH. An answer over ``OVER`` times its ceiling gets ONE request to write it
again shorter, every row still stated; still over, it is kept and counted
(``over``), never held.

CHECK, by code (``facts_check``). (a) every row stated: its numbers, and half
its content words in one sentence; (b) every number of the entry, "three days"
included, held by some row. Rows missing or stray numbers go to ONE repair
request, and the answer is checked again: a row still missing is counted, a
stray number still there is held under the number class by ``visit_check``
(``held_numbers``). (c) a repeat across paragraphs is reported only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ...stages.visit_check_rules import CITES, cite_text
from . import facts_check as FC
from .facts_merge import Row

#: Rows per write request before the rows are split by heading group.
SPLIT_AT = 250
GROUPS = (
    ("history", "complaint"),
    ("exam", "vital"),
    ("result",),
    ("impression",),
    ("treatment", "medication", "plan"),
)
#: An answer over this many times its ceiling is asked once to be shorter.
OVER = 1.1
LEVER = "visit_words_per_row"
Ask = Callable[[str, Callable[[Any, int], Any], str], Any]


@dataclass
class Para:
    heading: str
    text: str
    rows: list[str]


@dataclass
class Written:
    paras: list[Para] = field(default_factory=list)
    ceiling: int = 0
    words: int = 0
    over: int = 0
    shortened: int = 0
    repaired: int = 0
    missing: list[str] = field(default_factory=list)
    stray: list[str] = field(default_factory=list)
    calls: int = 0


def groups(rows: list[Row], split_at: int | None = None) -> list[list[Row]]:
    """The rows as one request, or over `split_at` (``SPLIT_AT``) as one per heading group (disjoint, in order)."""
    if len(rows) <= (SPLIT_AT if split_at is None else split_at):
        return [rows] if rows else []
    out = [[r for r in rows if r.cat in g] for g in GROUPS]
    rest = [r for r in rows if not any(r.cat in g for g in GROUPS)]
    return [g for g in out + [rest] if g]


def request(task: str, rows: list[Row], at_most: int, **more: Any) -> str:
    body: dict[str, Any] = {"task": task, "at_most_words": at_most,
                            "rows": [{"id": r.id, "cat": r.cat, "fact": r.fact, "neg": r.neg} for r in rows]}  # fmt: skip
    for k, v in more.items():
        if v:
            body[k] = v
    return json.dumps(body, indent=1, ensure_ascii=False)


def validator(rows: list[Row], hd: Any) -> Callable[[Any, int], list[Para] | None]:
    """A write answer as paragraphs: each under a heading of the menu, with
    text, naming at least one row of the request (else it could not be cited)."""
    ids = {r.id for r in rows}

    def check(data: Any, _attempt: int) -> list[Para] | None:
        got = data.get("paragraphs") if isinstance(data, dict) else None
        if not isinstance(got, list) or (rows and not got):
            return None
        out = []
        for p in got:
            h = hd.canon_heading(str(p.get("heading") or "")) if isinstance(p, dict) else None
            text = " ".join(CITES.sub(" ", str(p.get("text") or "")).split()) if isinstance(p, dict) else ""
            named = [str(x) for x in p.get("rows") or [] if str(x) in ids] if isinstance(p, dict) else []
            if h is None or not text or not named:
                return None
            out.append(Para(h, text, list(dict.fromkeys(named))))
        return out

    return check


def body(paras: list[Para]) -> str:
    return "\n\n".join(p.text for p in paras)


def words(paras: list[Para]) -> int:
    return len(re.findall(r"\S+", body(paras)))


def _ask(ask: Ask, task: str, rows: list[Row], at_most: int, hd: Any, key: str, w: Written, **more: Any) -> list[Para]:
    w.calls += 1
    return ask(request(task, rows, at_most, **more), validator(rows, hd), f"{key}.{task}")


def _shown(paras: list[Para]) -> list[dict[str, Any]]:
    return [{"heading": p.heading, "text": p.text, "rows": p.rows} for p in paras]


def write_group(ask: Ask, rows: list[Row], hd: Any, key: str, per_row: float, ignore: list[str]) -> Written:
    """One request's paragraphs: written, shortened once if over, checked and repaired once."""
    w = Written(ceiling=FC.ceiling(rows, per_row))
    paras = _ask(ask, "write", rows, w.ceiling, hd, key, w)
    if words(paras) > OVER * w.ceiling:
        w.shortened = 1
        paras = _ask(ask, "shorten", rows, w.ceiling, hd, key, w, paragraphs=_shown(paras))
    missing = FC.missing_rows(rows, body(paras))
    stray = FC.stray_numbers(rows, body(paras), ignore)
    if missing or stray:
        w.repaired = 1
        paras = _ask(ask, "repair", rows, w.ceiling, hd, key, w, paragraphs=_shown(paras),
                     missing=[r.id for r in missing], stray=stray)  # fmt: skip
        missing = FC.missing_rows(rows, body(paras))
        stray = FC.stray_numbers(rows, body(paras), ignore)
    w.paras, w.words = paras, words(paras)
    w.over = int(w.words > OVER * w.ceiling)
    w.missing, w.stray = [r.id for r in missing], stray
    return w


def write(ask: Ask, rows: list[Row], hd: Any, key: str, per_row: float, ignore: list[str]) -> Written:
    """The visit's paragraphs, one request or one per heading group (``groups``), joined in menu order."""
    out = Written()
    for n, g in enumerate(groups(rows), 1):
        w = write_group(ask, g, hd, f"{key}.g{n}", per_row, ignore)
        out.paras += w.paras
        out.ceiling += w.ceiling
        out.over += w.over
        out.shortened += w.shortened
        out.repaired += w.repaired
        out.missing += w.missing
        out.stray += w.stray
        out.calls += w.calls
    order = {h: i for i, h in enumerate(hd.canon)}
    out.paras.sort(key=lambda p: order.get(p.heading, len(order)))
    out.words = words(out.paras)
    return out


def entry(date: str, facility: str, paras: list[Para], by_id: dict[str, Row]) -> str:
    """The entry in the house form: the date line, the facility line naming the
    first heading, each further heading on its own line, every paragraph ending
    with the citation of the pages its rows were read from."""
    if not paras:
        return ""
    lines = [date, f"{facility} | {paras[0].heading}"]
    cur = paras[0].heading
    for p in paras:
        if p.heading != cur:
            lines += ["", p.heading]
            cur = p.heading
        cites = {(c[1], c[2]) for rid in p.rows for c in by_id[rid].cites}
        lines += ["", f"{p.text} {cite_text(cites)}"]
    return "\n".join(lines)


def repeats(paras: list[Para], ignore: list[str]) -> int:
    return FC.repeats(body(paras), ignore)


__all__ = ["GROUPS", "OVER", "SPLIT_AT", "Para", "Written", "entry", "groups", "repeats", "write", "write_group"]
