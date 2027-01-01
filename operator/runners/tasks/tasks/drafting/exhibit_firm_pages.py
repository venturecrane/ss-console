"""The firm's own leave-out rules for exhibit pages: ``response_scope.exhibits.pages``.

A records vendor prints the same words on its paper in front of and behind a
record (an order sheet, a word index). Those words are the vendor's, so the
repo carries none of them: the firm file names them, as a list of rules, each
in one closed shape, and the list is empty by default (an empty list leaves
nothing out). Each rule names the class it gives the page, one of the code's
leave-out classes (``exhibits.LEAVE_OUT``), and the number of lines from the
top of the page it reads (``lines``), plus exactly one of:

* ``phrase``: a sentence that appears in the first ``lines`` lines read as
  one text (a vendor sentence wraps over two lines and may have no final
  period). Whitespace is collapsed on both sides; the case is as written.
* ``title_line``: one of the first ``lines`` lines IS this text, whole
  (``lines: 1``: the page's first line).
* ``labels_all``: every one of these field labels appears in the first
  ``lines`` lines (an order sheet's fixed labels).
* ``line_pattern`` with ``count``: the page's first line matches this
  regular expression whole, and at least ``count`` of the first ``lines``
  lines do (a continuation page of bare code lines).

Lines are the page's non-empty lines, whitespace collapsed. Every rule is
code: a page either matches or not, and no model is asked (Law 18).

WHY (2026-12-02): the hand-corrected sets of six matters left out a vendor's
index sentence page on 71 of the 93 pages it is on and its order-sheet labels
on 13 of 15; the pages kept are in two documents of one matter. The rules
leave those pages out for a firm that names them; the replay key lists the
two documents' pages as exceptions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: The classes a firm rule may give a page: the code's own leave-out classes
#: that a page's words decide (a second copy is decided by bytes, and a
#: recorded statement by its whole document, so neither is a page rule).
CLASSES = ("cover", "authorization", "vendor_index", "blank", "vendor_invoice")
SHAPES = ("phrase", "title_line", "labels_all", "line_pattern")
#: The deepest a rule reads into a page, and the most rules a firm may name.
MAX_LINES = 200
MAX_RULES = 50
MAX_TEXT = 400


@dataclass(frozen=True)
class PageRule:
    cls: str
    lines: int
    phrase: str = ""
    title_line: str = ""
    labels_all: tuple[str, ...] = ()
    line_pattern: re.Pattern[str] | None = None
    count: int = 0

    def matches(self, lines: list[str]) -> bool:
        """Whether the page whose non-empty, collapsed lines these are matches."""
        top = lines[: self.lines]
        if self.phrase:
            return self.phrase in " ".join(top)
        if self.title_line:
            return self.title_line in top
        if self.labels_all:
            joined = " ".join(top)
            return all(lbl in joined for lbl in self.labels_all)
        pat = self.line_pattern
        return (
            pat is not None
            and bool(top)
            and bool(pat.fullmatch(top[0]))
            and sum(bool(pat.fullmatch(x)) for x in top) >= self.count
        )


def _norm(t: str) -> str:
    return " ".join(str(t).split())


def _text(v: object) -> bool:
    return isinstance(v, str) and 0 < len(_norm(v)) <= MAX_TEXT


def validate(body: object, where: str) -> list[str]:
    """The list's closed shape (module docstring); [] when it is valid."""
    if not isinstance(body, list) or len(body) > MAX_RULES:
        return [f"{where}: expected a list of at most {MAX_RULES} page rules"]
    out: list[str] = []
    for i, r in enumerate(body):
        w = f"{where}[{i}]"
        shapes = [s for s in SHAPES if isinstance(r, dict) and s in r]
        allowed = {"class", "lines", *shapes, *(("count",) if shapes == ["line_pattern"] else ())}
        if not isinstance(r, dict) or len(shapes) != 1 or not {"class", "lines"} <= set(r) or set(r) - allowed:
            out.append(f"{w}: expected {{class, lines}} and exactly one of {list(SHAPES)}"
                       " (line_pattern with count)")  # fmt: skip
            continue
        if r["class"] not in CLASSES:
            out.append(f"{w}.class: one of {list(CLASSES)}")
        n = r["lines"]
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= MAX_LINES:
            out.append(f"{w}.lines: a whole number from 1 to {MAX_LINES} (lines read from the top)")
        shape, v = shapes[0], r[shapes[0]]
        if shape in ("phrase", "title_line") and not _text(v):
            out.append(f"{w}.{shape}: the text, at most {MAX_TEXT} characters")
        if shape == "labels_all" and (not isinstance(v, list) or not v or not all(_text(x) for x in v)):
            out.append(f"{w}.labels_all: a list of one or more labels")
        if shape == "line_pattern":
            out += _pattern(w, v, r.get("count"), n)
    return out


def _pattern(w: str, v: object, k: object, n: object) -> list[str]:
    out = []
    if not _text(v):
        out.append(f"{w}.line_pattern: a regular expression, at most {MAX_TEXT} characters")
    else:
        try:
            re.compile(str(v))
        except re.error as exc:
            out.append(f"{w}.line_pattern: invalid regex ({exc})")
    top = n if isinstance(n, int) and not isinstance(n, bool) else MAX_LINES
    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= top:
        out.append(f"{w}.count: a whole number from 1 to lines (how many lines must match)")
    return out


def rules(firm_data: dict[str, Any] | None) -> tuple[PageRule, ...]:
    """The firm's page rules; () when it named none or they do not validate
    (``response_scope`` refuses such a firm file before any task runs)."""
    from .exhibit_plan import KEY
    from .response_scope import KEY as SCOPE

    scope = (firm_data or {}).get(SCOPE)
    ex = scope.get(KEY) if isinstance(scope, dict) else None
    body = ex.get("pages") if isinstance(ex, dict) else None
    if body is None or validate(body, "pages"):
        return ()
    return tuple(
        PageRule(
            cls=r["class"], lines=r["lines"], phrase=_norm(r.get("phrase") or ""),
            title_line=_norm(r.get("title_line") or ""),
            labels_all=tuple(_norm(x) for x in r.get("labels_all") or ()),
            line_pattern=re.compile(r["line_pattern"]) if "line_pattern" in r else None, count=int(r.get("count") or 0),
        )
        for r in body
    )  # fmt: skip


def page_lines(text: str) -> list[str]:
    """The page's non-empty lines, whitespace collapsed, in order."""
    return [x for x in (_norm(y) for y in (text or "").splitlines()) if x]


def class_of(text: str, firm_rules: tuple[PageRule, ...]) -> str | None:
    """The class of the first rule the page matches; None when none does."""
    if not firm_rules:
        return None
    lines = page_lines(text)
    return next((r.cls for r in firm_rules if r.matches(lines)), None)
