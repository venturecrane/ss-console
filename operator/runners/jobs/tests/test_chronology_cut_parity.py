"""The ported visit cut (packs/law_ca/chronology/cut) cuts the same visits as the old route's
(jobs/medchron/visits), on the same made-up pages. Delete this file when the old route is removed.

The pack may not import the old route; this test may, so it is the one place both copies meet. Every
input the ported cut's own tests give it (packs/law_ca/tests/test_chronology_cut_*.py, each test run with
the cut recorded), and the cases below that only this file needs, goes through both copies: the old one as
the old route called it ({file: text with page marks}, a labeller, the firm's aliases and settings), the
new one as the kind calls it (pages, the reader's rows, the birth date). Both must give the same visits
(id, date, facility, the lines each reads and the lines it sets aside, every line addressed by file, page
and line on its page; its word ceiling; its packets, the fact readers' text, character for character), the
same undated runs and the same residual pages with the same reasons.

Every file, name and date here is invented.
"""

from __future__ import annotations

import importlib
import inspect
from dataclasses import dataclass, field
from typing import Any

import pytest

from jobs.medchron.visits import cut as OLD, labels as OLD_L, packets as OLD_K, switches as OLD_SW, words as OLD_W
from packs.law_ca.chronology.cut import api as NEW
from packs.law_ca.tests import cut_support as cs

#: The new cut as the kind calls it, kept before ``_harvested`` records its calls.
_real_records = NEW.cut_records
#: The ported cut's test modules whose every cut is run through both copies.
PORTED = ("answer_key", "labels", "nonvisits", "residual", "rules", "stays", "undated", "api")


@dataclass
class Case:
    name: str
    files: dict[str, str]
    rows: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)
    dob: str | None = None
    aliases: dict[str, list[str]] | None = None
    classes: list[dict[str, Any]] = field(default_factory=list)
    off: tuple[str, ...] = ()
    reader: Any = None


class _Cfg:
    """The firm settings the old cut reads for its non-record page classes (its facility names come as
    ``firm_aliases``, so the cut reads them as the kind does)."""

    def __init__(self, classes: list[dict[str, Any]]) -> None:
        self.data = {("nonrecord", "page_classes"): classes}

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.data.get((section, key), default)


class _OldReader(OLD_L.Labeller):
    def __init__(self, answers: Any, dob: str | None) -> None:
        super().__init__(dob)
        self.answer = answers

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return self.answer(f, batch)


def _rows_reader(rows: dict[tuple[str, int], dict[str, Any]]) -> Any:
    return lambda f, batch: {pg.number: rows[(f["id"], pg.number)] for pg in batch if (f["id"], pg.number) in rows}


def _addr_map(text: str) -> dict[int, tuple[int, int]]:
    """Old line number in the file's text -> (page, line on the page), as ``cut_support.pages_of`` splits it."""
    out: dict[int, tuple[int, int]] = {}
    page, k = 1, 0
    for n, line in enumerate(text.splitlines()):
        if (m := cs._MARK.match(line)) is not None:
            page, k = int(m.group(1)), 0
            continue
        out[n] = (page, k)
        k += 1
    return out


#: The old route's packet size (``packets.packet_chars`` of the firm's 128,000 output tokens).
OLD_LIMIT = OLD_K.packet_chars(128_000)


def _old(case: Case) -> tuple[list[Any], list[Any], dict[Any, str]]:
    assert case.aliases or not case.classes, "a case with firm settings names the firm's facilities too"
    cfg = _Cfg(case.classes) if case.classes else None
    answer = case.reader.answers if case.reader is not None else _rows_reader(case.rows)
    dob = case.reader.dob if case.reader is not None else case.dob
    labels = _OldReader(answer, dob) if case.reader is not None or case.rows else None
    c = OLD.cut(case.files, cfg, firm_aliases=case.aliases, labels=labels, switches=OLD_SW.ALL_ON.off(case.off))
    where = {name: _addr_map(text) for name, text in case.files.items()}

    def addrs(sections: Any) -> set[tuple[str, int, int]]:
        return {(s.file_id, *where[s.file_id][i]) for s in sections for _, i, _ in s.lines}

    visits = []
    for v in c.visits.values():
        read = addrs(v.prints.kept) | addrs(a.section for a in v.prints.addenda)
        aside = sorted(addrs(a.section for a in v.set_aside) - read)
        words = OLD_W.ceiling(v)
        packets = [p.text for p in OLD_K.visit_packets(v, OLD_LIMIT, words)]
        visits.append((v.vid, v.date, v.facility, sorted(read), aside, words, packets))
    undated = [(u.facility or "", sorted(addrs([u]))) for fc in c.files for u in fc.undated]
    residual = {(str(fc.file["id"]), p): why for fc in c.files for p, why in fc.residual_pages.items()}
    return visits, undated, residual


def _new(case: Case) -> tuple[list[Any], list[Any], dict[Any, str]]:
    pages = [
        {"file": name, "page": pg.number, "text": pg.text}
        for name, text in case.files.items()
        for pg in cs.pages_of(text)
    ]
    rows = dict(case.rows)
    if case.reader is not None:
        for name, text in case.files.items():
            got = case.reader.answers({"id": name, "name": name}, cs.pages_of(text))
            rows |= {(name, n): row for n, row in got.items()}
    labels = {f"{f}#{p}": row for (f, p), row in rows.items()}
    dob = case.reader.dob if case.reader is not None else case.dob
    got = _real_records(pages, labels, dob, aliases=case.aliases, classes=case.classes, off=case.off)

    def addrs(spans: Any) -> list[tuple[str, int, int]]:
        return sorted((s.file, s.page, i) for s in spans for i in range(s.first, s.last))

    visits = [(v.vid, v.date, v.facility, addrs(v.spans), addrs(v.set_aside), v.words, [p.text() for p in v.packets])
              for v in got.visits if v.date]  # fmt: skip
    undated = [(v.facility, addrs(v.spans)) for v in got.visits if v.date is None]
    return visits, undated, dict(got.residual)


def _harvested() -> list[Case]:
    """Every cut the ported cut's own tests make, recorded as a case."""
    found: list[Case] = []
    real = cs.cut

    def record(files: dict[str, str], **kw: Any) -> Any:
        reader = kw.get("labels")
        found.append(Case(f"{test.__module__.rsplit('_', 1)[-1]}.{test.__name__}#{len(found)}", dict(files),
                          aliases=kw.get("firm_aliases"), classes=list(kw.get("classes") or ()),
                          off=tuple(kw.get("off") or ()), reader=reader))  # fmt: skip
        return real(files, **kw)

    real_records = NEW.cut_records

    def record_pages(pages: Any, labels: Any, born: Any, **firm: Any) -> Any:
        pages = list(pages)
        got = real_records(pages, labels, born, **firm)  # a refused input records no case
        files: dict[str, str] = {}
        for pg in sorted(pages, key=lambda pg: int(pg["page"])):
            files[pg["file"]] = files.get(pg["file"], "") + f"[p.{pg['page']}]\n{pg['text']}\n"
        rows = {(k.rsplit("#", 1)[0], int(k.rsplit("#", 1)[1])): dict(r) for k, r in labels.items()}
        order = {f: files[f] for f in dict.fromkeys(pg["file"] for pg in pages)}
        firm_classes, off = list(firm.get("classes") or ()), tuple(firm.get("off") or ())
        found.append(
            Case(f"api.{test.__name__}#{len(found)}", order, rows, born, firm.get("aliases"), firm_classes, off)
        )
        return got

    modules = [importlib.import_module(f"packs.law_ca.tests.test_chronology_cut_{m}") for m in PORTED]
    patched = [m for m in (*modules, cs) if getattr(m, "cut", None) is real]
    try:
        for m in patched:
            m.cut = record
        NEW.cut_records = record_pages
        for module in modules:
            for test in [f for n, f in vars(module).items() if n.startswith("test_") and callable(f)]:
                for args in _arguments(test):
                    try:
                        test(*args)
                    except (AssertionError, ValueError):
                        continue  # a test's own verdict is its file's to give; here only the two copies are compared
    finally:
        for m in patched:
            m.cut = real
        NEW.cut_records = real_records
    return found


def _arguments(test: Any) -> list[tuple[Any, ...]]:
    """The calls of one test: no arguments, or one per value of its parametrize mark."""
    if not inspect.signature(test).parameters:
        return [()]
    marks = [m for m in getattr(test, "pytestmark", []) if m.name == "parametrize"]
    return [(v,) for v in marks[0].args[1]] if marks else []


EXTRA = [
    Case("firm non-record class beside a visit", {"a.pdf": cs.doc(
        "FAX TRANSMITTAL\nDate of service: 04/02/2025\nPages: 3",
        "NORTHGATE MEDICAL CENTER\nOFFICE VISIT\nDate of service: 05/07/2025\nChief complaint: neck pain")},
        aliases={"Northgate Medical Center": ["NORTHGATE MEDICAL CENTER"]},
        classes=[{"name": "Fax cover", "patterns": [r"(?i)^\s*FAX TRANSMITTAL"]}]),
    Case("birth date refused, facility-less page joins by encounter id", {
        "a.pdf": cs.doc("NORTHGATE MEDICAL CENTER\nProgress Note\nDate of Service: 03/04/2025\nCSN: 7781234\n"
                        "Neck pain after a collision.", "Born 06/14/1986\nWBC 8.2"),
        "b.pdf": cs.doc("Nursing note\nDate of Service: 03/04/2025\nCSN: 7781234\nIce applied to the neck.")},
        rows={("a.pdf", 2): {"dates": [{"d": "06/14/1986", "r": "service"}], "starts": True}}, dob="1986-06-14"),
    Case("switches off", {"a.pdf": cs.doc(
        "EXPLANATION OF BENEFITS\nDate of service: 04/02/2025\nClaim number 55120\nProvider charge 240.00\n"
        "Plan paid 180.00\nPatient owes 60.00", "PROGRESS NOTE\nAssessment: neck tenderness on exam.\n"
        "Electronically signed by the provider 05/07/2025",
        "NORTHGATE MEDICAL CENTER\nOFFICE VISIT\nDate of service: 05/07/2025\nChief complaint: neck pain")},
        off=("nonvisit_demote", "dated_care_attach", "window_copies")),
]  # fmt: skip


def test_both_copies_cut_every_case_alike() -> None:
    cases = _harvested() + EXTRA
    assert len(cases) >= 70, f"only {len(cases)} cases harvested: a ported test module stopped calling the cut"
    differ = [case.name for case in cases if _old(case) != _new(case)]
    assert differ == [], differ


@pytest.mark.parametrize("case", EXTRA, ids=[c.name for c in EXTRA])
def test_the_extra_cases_cut_alike(case: Case) -> None:
    assert _old(case) == _new(case)
