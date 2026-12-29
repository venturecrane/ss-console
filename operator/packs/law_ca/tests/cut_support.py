"""The visit cut's tests in the shape the old route's tests were written in.

The old route's cut tests (runners/tasks/tests/test_visit_*.py) wrote each file as one text with page marks
(``doc``) and labelled pages through a reader answering per (file, page) (``Rows``). These helpers give the
ported cut the same inputs: ``cut`` splits each file at its page marks into the kind's pages and runs
``chronology.cut``'s own cut, so a test copied from the old route reads the same. Every file, name and
date in the tests is invented.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.chronology.cut import cut as CUT, labels as L, switches as SW
from packs.law_ca.chronology.cut.canon import AliasCanon
from packs.law_ca.chronology.cut.sections import Page, Section, cut_file

_MARK = re.compile(r"^\[p\.(\d+)\][^\n]*$", re.M)


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def d(as_printed: str, role: str) -> dict[str, str]:
    return {"d": as_printed, "r": role}


def pages_of(text: str) -> list[Page]:
    """A file's text with page marks as the kind's pages: each page's text without its mark."""
    marks = list(_MARK.finditer(text))
    if not marks:
        return [Page(1, text)]
    out = []
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        body = text[m.end() : end]
        out.append(Page(int(m.group(1)), body[1:] if body.startswith("\n") else body))
    return [Page(p.number, p.text[:-1] if p.text.endswith("\n") else p.text) for p in out]


class Reader:
    """A reader's answers per page, accepted by code (``labels.page_label``): the cut's ``labels``."""

    def __init__(self, dob: str | None = None) -> None:
        self.dob = L.iso(dob)

    def answers(self, f: dict[str, Any], batch: list[Page]) -> dict[int, dict[str, Any]]:
        raise NotImplementedError

    def __call__(self, f: dict[str, Any], pages: list[Page], canon: Any = None) -> dict[int, L.Label]:
        rows = self.answers(f, pages)
        return {pg.number: L.page_label(rows[pg.number], pg.text, self.dob, canon) for pg in pages if pg.number in rows}


class Rows(Reader):
    """A reader answering from {(file, page): row}; unlisted pages are not labelled."""

    def __init__(self, rows: dict[tuple[str, int], dict[str, Any]], dob: str | None = None) -> None:
        super().__init__(dob)
        self.rows = rows

    def answers(self, f: dict[str, Any], batch: list[Page]) -> dict[int, dict[str, Any]]:
        return {pg.number: self.rows[(f["id"], pg.number)] for pg in batch if (f["id"], pg.number) in self.rows}


def cut(
    files: dict[str, str],
    *,
    labels: Any = None,
    firm_aliases: dict[str, list[str]] | None = None,
    classes: Any = (),
    off: tuple[str, ...] = (),
) -> CUT.Cut:
    """The files ({name: text with page marks}) cut into visits by the ported cut."""
    rows = [({"id": name, "name": name}, pages_of(text)) for name, text in files.items()]
    canon = AliasCanon(firm_aliases) if firm_aliases else None
    return CUT.cut(rows, canon=canon, classes=classes, labels=labels, switches=SW.ALL_ON.off(off))


def all_placed(c: CUT.Cut) -> None:
    assert CUT.partition_problems(c) == [] and CUT.date_problems(c) == []


def pages_in(v: CUT.Visit) -> set[int]:
    return {p for s in v.prints.kept for p in s.pages}


def sections(text: str, name: str) -> list[Section]:
    """One file's dated sections in file order, as the cut makes them before it groups visits."""
    return cut_file(1, {"id": name, "name": name}, pages_of(text), (), None).sections


def lines_of(sections: list[Section]) -> set[tuple[str, int, int]]:
    """(file, page, line) of every line of the sections."""
    return {(s.file_id, p, i) for s in sections for p, i, _ in s.lines}
