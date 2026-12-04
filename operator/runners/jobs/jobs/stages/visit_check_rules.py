"""The pure checks of `visit_check` ($0, no I/O): values, negations, citations,
fabrication and coverage (plan chron-visit-first, step 4).

Salvaged from ``visit_once_check``: ``prep`` puts dates, times and thousands in
one spelling so a value is compared, never its spelling; ``number_keys`` and
``key_pool`` are the values a text states outside its citations.

* ``fabrication(entry_paras, pages)``: per paragraph, a number on no cited
  page (``widen_to`` when its labelled clinical value is printed on another
  page given), a negation whose object words share no negated sentence on a
  cited page, a positive finding the cited pages state only negated, and a
  citation of a page not given.
* ``coverage(entry_text, sections)``: the clinical values, drug names and
  negated findings the sections state and the entry does not; grid lines and
  home-medication lists are never items.

Not seen, by design: a change of wording with no number, negation, value or
drug in it. That rests on the single request reading every print.
"""

from __future__ import annotations

import re
from typing import Any, Hashable, Iterable

from ..medchron.update.values import clinical_values, fact_number_list, fact_numbers, norm_number

Key = tuple[Hashable, int]

# ---- values in one spelling (salvaged from visit_once_check) ----------------------
_MONTH_NAMES = (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
                ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
                ("oct", "october"), ("nov", "november"), ("dec", "december"))  # fmt: skip
MONTHS = {m: i for i, names in enumerate(_MONTH_NAMES, 1) for m in names}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DASHED = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{2}|\d{4})\b")
_THOUSANDS = re.compile(r"(?<![\d.,/:])(\d{1,3})((?:,\d{3})+)(?![\d,])")
CITES = re.compile(r"\((?:Exhibit \d+[^()]*|FILE:[^()]*)\)")
FILE_CITE = re.compile(r"\(FILE:\s*((?:(?!,\s*p\.).)+?)((?:,\s*p\.\s*[0-9,\s\-]+)+)\)")
EX_CITE = re.compile(r"\(Exhibit (\d+)(?:\s*-\s*p\.\s*([0-9,\s\-]+?))?\s*\)")
TRAILING_CITES = re.compile(r"(?:\s*" + CITES.pattern + r")+\.?\s*$")

NEGATION = frozenset("no not denies denied deny without negative none never absent unremarkable".split())
HEDGE = frozenset("possible possibly probable probably likely unlikely suspected suspect suspicious questionable "
                  "may might cannot uncertain versus vs".split())  # fmt: skip
SIDE = frozenset("left right bilateral bilaterally".split())
#: The negation cues read in a sentence: NEGATION plus the plan's phrases.
NEG_CUE = re.compile(r"(?i)(?<![\w/])(?:ruled? out|rules out|r/o|negative for|free of|"
                     + "|".join(sorted(NEGATION, key=len, reverse=True)) + r")(?![\w/])")  # fmt: skip
SCOPE_END = re.compile(r"(?i)\bbut\b|\bhowever\b|;")
LIST_SEP = re.compile(r"(?i),|\bor\b|\band\b|\bnor\b|/(?!o\b)")
_STOP = frozenset(
    """the and for with was were are has had have his her their there this that these those any
    acute evidence signs sign significant obvious patient seen noted found identified present reported evident
    appreciated observed today also complaints complaint other further history from into onto upon per its
    who which while been being does did very more less some all new recent given""".split()
)


def prep(text: str) -> str:
    """Citations out; dates in one spelling (m/d/yyyy); thousands separators out."""
    t = CITES.sub(" ", text or "")
    t = _MDY_NAME.sub(lambda m: f"{MONTHS[m.group(1).lower()]}/{int(m.group(2))}/{m.group(3)}", t)
    t = _DMY_NAME.sub(lambda m: f"{MONTHS[m.group(2).lower()]}/{int(m.group(1))}/{m.group(3)}", t)
    t = _ISO.sub(lambda m: f"{int(m.group(2))}/{int(m.group(3))}/{m.group(1)}", t)
    t = _DASHED.sub(lambda m: f"{int(m.group(1))}/{int(m.group(2))}/{m.group(3)}", t)
    return _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(",", ""), t)


def key_of(tok: str) -> str:
    """A time keys as ``t HH:MM`` (AM/PM resolved when stated), never as a number."""
    m = re.fullmatch(r"t24 (\d{2}):(\d{2}(?::\d{2})?)", tok)
    if m:
        return f"t {int(m.group(1)):02d}:{m.group(2)}"
    m = re.fullmatch(r"t12 (\d{1,2}):(\d{2}(?::\d{2})?)([ap])m", tok)
    if m:
        return f"t {int(m.group(1)) % 12 + (12 if m.group(3) == 'p' else 0):02d}:{m.group(2)}"
    m = re.fullmatch(r"t\? (\d{1,2}):(\d{2}(?::\d{2})?)", tok)
    return f"t {int(m.group(1)):02d}:{m.group(2)}" if m else tok


def number_keys(text: str) -> list[str]:
    """The values `text` states outside its citations, one key each."""
    return sorted({key_of(t) for t in fact_numbers(prep(text))})


def key_pool(text: str) -> set[str]:
    return {key_of(t) for t in fact_number_list(prep(text))}


def values(text: str) -> set[str]:
    return clinical_values(prep(text))


def value_number(cv: str) -> str:
    """The number of a clinical value (``bp 142/88`` -> 142/88, ``10 mg`` -> 10)."""
    return next((norm_number(t) for t in cv.split() if any(c.isdigit() for c in t)), "")


# ---- words, sentences and negations ------------------------------------------------
def stem(w: str) -> str:
    w = w.lower()
    if len(w) > 4 and w.endswith("es") and not w.endswith("ses"):
        return w[:-2] if w[-3] in "hsxz" else w[:-1]
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def content(text: str, n: int | None = None) -> list[str]:
    out = [stem(w) for w in re.findall(r"[A-Za-z][A-Za-z\-]+", text)
           if len(w) >= 3 and w.lower() not in _STOP and not NEG_CUE.fullmatch(w)]  # fmt: skip
    return out[:n] if n else out


def sentences(text: str) -> list[str]:
    t = CITES.sub(" ", text or "")
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", t) if s.strip()]


def split_neg(sentence: str) -> tuple[str, str, str] | None:
    """(before the first negation cue, its scope up to but/however/;, the rest), or None."""
    m = NEG_CUE.search(sentence)
    if not m:
        return None
    rest = sentence[m.end() :]
    end = SCOPE_END.search(rest)
    cut = end.start() if end else len(rest)
    return sentence[: m.start()], rest[:cut], rest[cut:]


def negated_objects(sentence: str) -> list[tuple[str, ...]]:
    """Each listed object of the sentence's negation, as its first two content words."""
    got = split_neg(sentence)
    if got is None:
        return []
    out = []
    for chunk in LIST_SEP.split(got[1]):
        ws = tuple(content(chunk, 2))
        if ws and ws not in out:
            out.append(ws)
    return out


def negated_in(objs: tuple[str, ...], text: str) -> bool:
    """One sentence of `text` states a negation and every object word."""
    for s in sentences(text):
        if NEG_CUE.search(s) and set(objs) <= set(content(s)):
            return True
    return False


def parts(sentence: str) -> list[tuple[str, bool]]:
    """The sentence as (text, inside a negation's scope) segments, every cue read."""
    out, rest = [], sentence
    while rest.strip():
        got = split_neg(rest)
        if got is None:
            out.append((rest, False))
            break
        out += [(got[0], False), (got[1], True)]
        rest = got[2]
    return out


def only_negated(word: str, text: str) -> bool:
    """`text` states `word`, and every time inside a negation's scope."""
    seen = False
    for s in sentences(text):
        for seg, neg in parts(s):
            if word in content(seg):
                if not neg:
                    return False
                seen = True
    return seen


# ---- citations ------------------------------------------------------------------------
def expand(spec: str, cap: int = 500) -> list[int]:
    out: list[int] = []
    for part in (spec or "").split(","):
        a, _, b = part.strip().partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        out.extend(range(lo, min(hi, lo + cap) + 1))
    return out


def file_name(raw: str) -> str:
    return re.sub(r"\s*\[fileId [^\]]*\]", "", raw).strip()


def cites_of(text: str, alias: dict[str, Hashable] | None = None) -> set[Key]:
    """(file, page) of every citation; a FILE name maps through `alias` (name -> exhibit)."""
    out: set[Key] = set()
    for name, spec in FILE_CITE.findall(text or ""):
        k = file_name(name)
        k2: Hashable = (alias or {}).get(k, k)
        out |= {(k2, p) for g in re.split(r",\s*p\.\s*", spec) for p in expand(g.strip(", p."))}
    for ex, spec in EX_CITE.findall(text or ""):
        out |= {(int(ex), p) for p in expand(spec)}
    return out


def cite_text(pages: Iterable[Key]) -> str:
    """``(Exhibit 4 - p. 3, 15)`` per exhibit; ``(FILE: name, p. 2)`` for a file with no number."""
    by: dict[Hashable, list[int]] = {}
    for k, p in sorted(set(pages), key=lambda kp: (str(type(kp[0])), str(kp[0]), kp[1])):
        by.setdefault(k, []).append(p)
    return " ".join(f"(Exhibit {k} - p. {', '.join(map(str, ps))})" if isinstance(k, int)
                    else f"(FILE: {k}, p. {', '.join(map(str, ps))})" for k, ps in by.items())  # fmt: skip


# ---- fabrication ---------------------------------------------------------------------
def _number_problems(i: int, para: str, cited: list[Key], pages: dict[Key, str]) -> list[dict[str, Any]]:
    pool = set().union(*(key_pool(pages[k]) for k in cited)) if cited else set()
    out = []
    for k in number_keys(para):
        if k in pool:
            continue
        cvs = [cv for cv in values(para) if value_number(cv) == k]
        widen = sorted((pk for pk, t in pages.items() if pk not in cited and any(cv in values(t) for cv in cvs)),
                       key=str) if cvs else []  # fmt: skip
        out.append({"para": i, "kind": "number", "item": k.removeprefix("t "), "widen_to": widen or None})
    return out


def fabrication(entry_paras: list[str], pages: dict[Any, str], alias: dict[str, Hashable] | None = None) -> list[dict]:
    """One dict per problem: ``{"para", "kind", "item", "widen_to"}``. `pages` is
    {(file, page): text} of the visit's KEPT pages."""
    out: list[dict[str, Any]] = []
    for i, para in enumerate(entry_paras):
        cites = cites_of(para, alias)
        if not cites:
            out.append({"para": i, "kind": "citation", "item": "uncited", "widen_to": None})
        for k in sorted(cites - set(pages), key=str):
            out.append({"para": i, "kind": "citation", "item": f"{k[0]} p. {k[1]}", "widen_to": None})
        cited = [k for k in cites if k in pages]
        text = "\n".join(pages[k] for k in cited)
        out += _number_problems(i, para, cited, pages)
        for s in sentences(para):
            for objs in negated_objects(s):
                if not negated_in(objs, text):
                    out.append({"para": i, "kind": "negation", "item": " ".join(objs), "widen_to": None})
            for w in dict.fromkeys(w for seg, neg in parts(s) if not neg for w in content(seg)):
                if len(w) >= 4 and only_negated(w, text):
                    out.append({"para": i, "kind": "finding", "item": w, "widen_to": None})
    return out


def unfixable(problems: list[dict]) -> list[dict]:
    return [p for p in problems if not p.get("widen_to")]


# ---- coverage ------------------------------------------------------------------------
_HOME = re.compile(r"(?i)^\s*(?:(?:home|current|outpatient|active|prior to admission|pta|discharge home)\s+"
                   r"med(?:ication)?s?\b|med(?:ication)?s?\s+(?:prior to admission|at home|list|reconciliation)\b)")  # fmt: skip
_HEADING = re.compile(r"^\s*[A-Za-z][A-Za-z /&()-]{1,60}:\s*$")


def _drugs() -> frozenset[str]:
    from ..medchron.audit.anchors import DRUG_ALLOWLIST

    return frozenset(DRUG_ALLOWLIST)


def grid_line(line: str) -> bool:
    """A flowsheet or treatment-log row: columns, or more numbers than words."""
    nums = len(re.findall(r"\d+(?:[./:]\d+)*%?", line))
    alpha = len(re.findall(r"[A-Za-z]{2,}", line))
    return line.count("|") >= 2 or line.count("\t") >= 2 or (nums >= 4 and alpha < nums)


def scaffold(line: str) -> bool:
    s = line.strip()
    return s.startswith("=== FILE:") or bool(re.fullmatch(r"\[p\.\d+\]", s)) or (s.startswith("[") and s.endswith("]"))


def countable_lines(text: str) -> list[str]:
    """The lines coverage reads: no grid line, no home-medication list, no packet scaffolding."""
    out, in_home = [], False
    for line in (text or "").splitlines():
        if not line.strip():
            in_home = False
            continue
        if _HOME.match(line):
            in_home = True
            continue
        if in_home and (_HEADING.match(line) or (line.isupper() and len(line.split()) <= 6)):
            in_home = False
        if in_home or scaffold(line) or grid_line(line):
            continue
        out.append(line)
    return out


def items_of(text: str) -> dict[str, tuple[str, Any]]:
    """label -> (kind, what an entry must state) for the countable lines of `text`."""
    out: dict[str, tuple[str, Any]] = {}
    body = "\n".join(countable_lines(text))
    for cv in sorted(values(body)):
        out.setdefault(f"value {cv}", ("value", cv))
    low = body.lower()
    for d in sorted(_drugs()):
        if re.search(rf"(?<![a-z]){re.escape(d)}(?![a-z])", low):
            out.setdefault(f"drug {d}", ("drug", d))
    for s in sentences(body):
        for objs in negated_objects(s):
            out.setdefault(f"negated {' '.join(objs)}", ("negated", objs))
    return out


def covered(kind: str, what: Any, entry: str) -> bool:
    if kind == "value":
        return what in values(entry) or value_number(what) in key_pool(entry)
    if kind == "drug":
        return re.search(rf"(?<![a-z]){re.escape(what)}(?![a-z])", entry.lower()) is not None
    return negated_in(what, entry)


def misses(entry_text: str, sections: Iterable[Any]) -> list[tuple[str, str]]:
    """(kind, label) of each item the sections state and the entry does not."""
    seen: dict[str, tuple[str, Any]] = {}
    for s in sections:
        for label, item in items_of(s if isinstance(s, str) else s.text).items():
            seen.setdefault(label, item)
    return [(k, label) for label, (k, what) in seen.items() if not covered(k, what, entry_text)]


def coverage(entry_text: str, sections: Iterable[Any]) -> list[str]:
    """Items (clinical values, drug names, negated findings) the kept sections
    state and the entry does not; grid lines and home-medication lists never."""
    return [label for _, label in misses(entry_text, sections)]
