"""A visit's entry written from its rows: the write run's request and reply, the code checks the old route
ran on it, and the entry in the house form. $0 itself; the runs between are the kind's.

Ported from the old route (``runners/jobs/jobs/medchron/visits/fact_write.py``), unchanged in what each
function does; the order of runs and the code endings are ``finish``. The parity test runs both on the same
made-up rows until the old route is removed.

THE REQUEST (``request``). ``{"task", "at_most_words", "rows": [{"id", "cat", "fact", "neg"}], ...}``, the
task ``write``, ``repair`` (with ``paragraphs``, ``missing``, ``wrong``, ``stray``) or ``shorten`` (with
``paragraphs``, ``restated``). The ceiling is ``check.ceiling``: 9.5 words a row. Over ``SPLIT_AT`` rows
(250) the rows are cut by heading group (``GROUPS``) into separate requests over disjoint rows
(``groups``), and the paragraphs are joined in menu order.

THE REPLY (``paragraphs``). ``{"paragraphs": [{"heading", "text", "rows"}]}``: each under a heading of the
firm's menu, with text, naming at least one row of the request (else it could not be cited). Citations the
reply writes are taken out: code writes every citation, from the pages of the rows a paragraph names, so a
citation can only name a page a row was read from.

THE ENTRY (``entry``). The date line, the facility line naming the first heading, each further heading on
its own line, the paragraphs under a heading joined up to ``JOIN_WORDS`` words (``joined``), every
paragraph ending with ONE citation of the pages its rows were read from, one bracket per file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from packs.law_ca.chronology.facts import check as FC
from packs.law_ca.chronology.facts.negation import content, sentences
from packs.law_ca.chronology.facts.numbers import CITES, cite_text, number_keys
from packs.law_ca.chronology.facts.rows import Row, digits


def _heading_key(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().rstrip(":")).lower().replace(" and ", " & ")


#: Separators the menu is joined by, in order of preference; the first no heading holds is used.
MENU_SEPARATORS = (" | ", " ; ", " ~ ", " # ", " \u00a7 ", " \u2016 ")


@dataclass(frozen=True)
class Headings:
    """The firm's heading menu, in its order (the old route's ``merge_falsify.Headings``)."""

    canon: tuple[str, ...]

    def canon_heading(self, line: str) -> str | None:
        """The menu's heading `line` names (case, spacing, a trailing colon and "and" for "&" aside), else None.
        Both sides are read the same way: the old route's copy read only `line` so, and so never matched a
        menu heading spelled with "and"."""
        s = _heading_key(line)
        whole = next((h for h in self.canon if _heading_key(h) == s), None)
        if whole is not None or not s:
            return whole
        # A firm heading may hold " / " ("Discharge / Discontinuation in Care"); a reply naming one half of
        # exactly one such heading names that heading. A half two headings share names neither.
        halves = [h for h in self.canon if " / " in h and s in {_heading_key(x) for x in h.split(" / ")}]
        return halves[0] if len(halves) == 1 else None

    def separator(self) -> str:
        """The first of `MENU_SEPARATORS` no menu heading holds, so the menu cannot be read as more headings."""
        sep = next((sep for sep in MENU_SEPARATORS if not any(sep.strip() in h for h in self.canon)), None)
        if sep is None:
            raise ValueError("every menu separator is held by a firm heading")
        return sep

    def menu(self) -> str:
        """The menu as the write brief names it. Never joined by " / ": a firm heading can hold one."""
        return self.separator().join(self.canon)


@dataclass
class Para:
    heading: str
    text: str
    rows: list[str]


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
#: Paragraphs under one heading are joined into one cited paragraph up to this many words.
JOIN_WORDS = 400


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


def paragraphs(data: Any, rows: list[Row], hd: Headings) -> list[Para] | None:
    """A write run's reply as paragraphs (THE REPLY), or None when it is not that shape."""
    ids = {r.id for r in rows}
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


def body(paras: list[Para]) -> str:
    return "\n\n".join(p.text for p in paras)


def words(paras: list[Para]) -> int:
    """The paragraphs' words as the entry counts them (``facts_check.words``): the headings after the first and
    the text; the date line, the facility line with its first heading, and the citations out."""
    if not paras:
        return 0
    lines, cur = ["date", f"facility | {paras[0].heading}"], paras[0].heading
    for p in paras:
        if p.heading != cur:
            lines, cur = lines + [p.heading], p.heading
        lines.append(p.text)
    return FC.words("\n".join(lines))


def _words_of(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def in_paragraph(row: Row, para: str) -> bool:
    """`row` stated across one paragraph: every number of it in a sentence naming the row's own words
    (``facts_check.anchored``), every side, site and degree word of it in `para` and half its content words,
    with its polarity (``facts_check.polarity``: a negated row's key words inside one sentence's negation, a
    positive row's finding words not only negated)."""
    text = digits(CITES.sub(" ", para))
    if not FC.anchored(row, sentences(text)):
        return False
    if not _words_of(row.fact) & FC.MUST_MATCH <= _words_of(text):
        return False
    have, want = set(content(text)), set(content(digits(row.fact)))
    if not set(content(row.site)) <= have or 2 * len(want & have) < len(want):
        return False
    return FC.polarity(row, text)


def _covers(a: Row, b: Row) -> bool:
    """Every content word of `b`'s fact is one of `a`'s."""
    return set(content(digits(b.fact))) <= set(content(digits(a.fact)))


def restated(rows: list[Row], paras: list[Para]) -> list[str]:
    """The rows stated a second time: named by two paragraphs, or stated whole (one sentence holding every
    content word of it, ``facts_check.stated`` on that sentence) in a paragraph that does not name it. A
    paragraph naming a row of its own that holds those words is not a repeat: two rows the record states
    (an impression that repeats a finding) are each kept."""
    by_id = {r.id: r for r in rows}
    out = []
    for r in rows:
        want = set(content(digits(r.fact)))
        if sum(r.id in p.rows for p in paras) > 1:
            out.append(r.id)
            continue
        for p in paras:
            if not want or r.id in p.rows or any(_covers(by_id[x], r) for x in p.rows if x in by_id):
                continue
            text = digits(CITES.sub(" ", p.text))
            pool = set(number_keys(text))
            if any(want <= set(content(s)) and FC.stated(r, [s], pool) for s in sentences(text)):
                out.append(r.id)
                break
    return out


#: A verdict that counts as stated (``facts_check.verdict``).
SAID = ("stated", "loose")
#: A verdict for a row the entry states wrongly: corrected by the repair, never added to.
WRONG = ("polarity", "number")


def verdicts(rows: list[Row], paras: list[Para]) -> dict[str, str]:
    """Each row's ``facts_check.verdict`` on the paragraphs: stated, loose, absent, polarity or number."""
    texts = [p.text for p in paras]
    return {r.id: FC.verdict(r, texts, rows) for r in rows}


def _of(v: dict[str, str], kinds: tuple[str, ...]) -> list[str]:
    return [rid for rid, k in v.items() if k in kinds]


def unstated(rows: list[Row], paras: list[Para]) -> list[Row]:
    """The rows neither one sentence (``facts_check.stated``) nor one paragraph (``in_paragraph``) states."""
    return [r for r in FC.missing_rows(rows, body(paras)) if not any(in_paragraph(r, p.text) for p in paras)]


def appended(rows: list[Row], missing: list[Row], paras: list[Para], hd: Headings) -> list[Para]:
    """`paras` with each missing row written by code as one sentence from its fact clause, at the end of the
    last paragraph its category sits in (else the menu's last heading's), naming the row there so the
    paragraph's one citation takes its pages."""
    cat_of = {r.id: r.cat for r in rows}
    out = [Para(p.heading, p.text, list(p.rows)) for p in paras]
    for r in missing:
        home = next((p for p in reversed(out) if any(cat_of.get(x) == r.cat for x in p.rows)), None)
        home = home or next((p for p in reversed(out) if p.heading == hd.canon[-1]), None)
        if home is None:
            home = Para(hd.canon[-1], "", [])
            out.append(home)
        text = " ".join(r.fact.split()).rstrip(".;, ")
        home.text = f"{home.text} {text[:1].upper()}{text[1:]}.".strip()
        home.rows.append(r.id)
    order = {h: i for i, h in enumerate(hd.canon)}
    return sorted(out, key=lambda p: order.get(p.heading, len(order)))


def attach(rows: list[Row], paras: list[Para], hd: Headings) -> tuple[list[Para], list[str], list[str]]:
    """(paragraphs, rows attached, rows appended): each row no paragraph names is named by the paragraph that
    states it (``facts_check.verdict`` stated or loose), else written by code (``appended``), so every row's pages are cited."""
    out = [Para(p.heading, p.text, list(p.rows)) for p in paras]
    named = {rid for p in out for rid in p.rows}
    attached, gone = [], []
    for r in rows:
        if r.id in named:
            continue
        home = next((p for p in out if FC.verdict(r, [p.text], rows) in SAID), None)
        if home is None:
            gone.append(r)
        else:
            home.rows.append(r.id)
            attached.append(r.id)
    return (appended(rows, gone, out, hd) if gone else out), attached, [r.id for r in gone]


def joined(paras: list[Para], most: int = JOIN_WORDS) -> list[Para]:
    """Consecutive paragraphs under one heading as one, while the joined text stays within `most` words."""
    out: list[Para] = []
    for p in paras:
        last = out[-1] if out else None
        if last and last.heading == p.heading and len(f"{last.text} {p.text}".split()) <= most:
            out[-1] = Para(last.heading, f"{last.text} {p.text}", last.rows + [r for r in p.rows if r not in last.rows])
        else:
            out.append(Para(p.heading, p.text, list(p.rows)))
    return out


def entry(date: str, facility: str, paras: list[Para], by_id: dict[str, Row]) -> str:
    """The entry in the house form: the date line, the facility line naming the
    first heading, each further heading on its own line, the paragraphs under a
    heading joined (``joined``), every paragraph ending with ONE citation of the
    pages its rows were read from, pages as ranges, one bracket per file."""
    if not paras:
        return ""
    paras = joined(paras)
    lines = [date, f"{facility} | {paras[0].heading}"]
    cur = paras[0].heading
    for p in paras:
        if p.heading != cur:
            lines += ["", p.heading]
            cur = p.heading
        cites = {(c[1], c[2]) for rid in p.rows for c in by_id[rid].cites}
        lines += ["", f"{p.text} {cite_text(cites)}"]
    return "\n".join(lines)


def cite_words(entry_text: str) -> int:
    """The words the entry's citations take."""
    return sum(len(m.group(0).split()) for m in CITES.finditer(entry_text or ""))


def repeats(paras: list[Para], ignore: list[str]) -> int:
    return FC.repeats(body(paras), ignore)


__all__ = ["GROUPS", "JOIN_WORDS", "OVER", "SPLIT_AT", "Headings", "Para", "appended", "attach", "body", "cite_words",
           "entry", "groups", "in_paragraph", "joined", "paragraphs", "repeats", "request", "restated", "unstated",
           "verdicts", "words"]  # fmt: skip
