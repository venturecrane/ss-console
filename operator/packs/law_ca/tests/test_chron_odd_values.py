"""Values that hold every delimiter the chronology's steps once encoded data with, run through the whole kind.

The class (2026-12-10): a packet's FILE header misread when a file name held a bracket (#4504), and a heading
menu joined by " / " misread when a firm heading held a slash (#4505). Neither value here is taken from those two
cases: a file name holding "=== ", brackets, quotes and a line separator (U+2028), and a firm heading holding
" | ", " / ", a colon and brackets, beside a facility whose name holds " | ". This file imports nothing the
structured carriers added (``facts.packet``, ``entry_parts``), so it runs, and fails, on the code before them.

Every name, date and value is invented.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import chron_support as cs, visit_support as vs
from document_deliverables.runs.api import Done


def _even(name: str) -> str:
    """A name with its spacing and line separators evened out, as an agent copying it might write it."""
    flat = "".join(" " if unicodedata.category(c) in ("Zl", "Zp", "Cc") else c for c in name)
    return " ".join(unicodedata.normalize("NFKC", flat).split())


ODD_FILE = '=== "Intake" [v2] (copy) final.pdf'
ODD_HEADING = "Discharge | Follow-up: Plan [as ordered] / Return"
ODD_FACILITY = "NORTHGATE | MEDICAL CENTER"


def _careful_facts(pages_txt: str) -> dict[str, Any]:
    """A fact reader that reads a header as an agent does: the name runs to the header's last " (fileId ", and it
    copies the name as printed (a line separator printed as a space)."""
    rows: list[dict[str, Any]] = []
    name = None
    for block in re.split(r"(?m)^(?==== FILE: |\[p\.\d+\])", pages_txt):
        first = block.split("\n", 1)[0]
        if first.startswith("=== FILE: ") and first.endswith(") ==="):
            name = first[len("=== FILE: ") : first.rindex(" (fileId ")]
            continue
        m = re.match(r"\[p\.(\d+)\]\n(.*)", block, re.S)
        if m is None or name is None:
            continue
        key = next((k for k in vs.FACTS if k[1] == int(m.group(1)) and _even(k[0]) == _even(name)), None)
        found = vs.FACTS.get(key, []) if key else []
        if key == (vs.PT, 1):
            found = vs.SESSION_FACTS.get(next((s for s in vs.SESSION_FACTS if s in m.group(2)), ""), [])
        rows += [{"neg": False, "concept": "", "site": "", "side": "", "status": "present", "value": "", "when": "",
                  **f, "file": name, "p": int(m.group(1))} for f in found]  # fmt: skip
    return {"rows": rows, "codes": [], "billing": [], "conflicts": [], "left_out": []}


def _units(pages_txt: str) -> list[tuple[str, int, str]]:
    """(file, page, text) of every page a chunk shows, its header read as ``_careful_facts`` reads it."""
    out, name = [], None
    for block in re.split(r"(?m)^(?==== FILE: |\[p\.\d+\])", pages_txt):
        first = block.split("\n", 1)[0]
        if first.startswith("=== FILE: ") and first.endswith(") ==="):
            name = first[len("=== FILE: ") : first.rindex(" (fileId ")]
        elif (m := re.match(r"\[p\.(\d+)\]\n(.*)", block, re.S)) and name is not None:
            out.append((name, int(m.group(1)), m.group(2)))
    return out


def _measure(ctx: vs.Ctx) -> None:
    """The bar's two readers, reading headers as ``_careful_facts`` does (chron_support.measure_answer's rules)."""

    def answer(kept: dict[str, bytes]) -> dict[str, Any]:
        pages_txt, entry = kept["pages.txt"].decode(), kept["entry.txt"].decode()
        said = [
            (int(m.group(1)), m.group(2)) for m in map(re.compile(r"^S(\d+): (.*)$").match, entry.splitlines()) if m
        ]
        low = " ".join(t.lower() for _, t in said)
        units = _units(pages_txt)
        on = {(f, p): t for f, p, t in units}
        missing = [{"fact": r["fact"], "file": r["file"], "p": r["p"]} for r in _careful_facts(pages_txt)["rows"]
                   if cs._printed_on(r["fact"], on.get((r["file"], r["p"]), "")) and r["fact"].lower() not in low]  # fmt: skip
        held = [{"s": n, "file": f, "p": p} for n, t in said
                for f, p, _ in [next(((f, p, x) for f, p, x in units if cs._printed_on(t, x)), ("", 0, ""))] if f]  # fmt: skip
        return {"measure.json": {"missing": missing, "supported": held}}

    ctx.over["measure:"] = answer


def _rename(monkeypatch: pytest.MonkeyPatch, old: str, new: str) -> None:
    """The made-up matter with one file renamed, every table of it keyed by the new name."""
    swap = {k: k if k[0] != old else (new, k[1]) for k in {*vs.TEXTS, *vs.FACTS}}
    monkeypatch.setattr(vs, "TEXTS", {swap[k]: v for k, v in vs.TEXTS.items()})
    monkeypatch.setattr(vs, "FACTS", {swap[k]: v for k, v in vs.FACTS.items()})
    monkeypatch.setattr(vs, "ED" if old == vs.ED else "PT", new)
    monkeypatch.setattr(vs, "facts_answer", _careful_facts)


def test_a_file_name_holding_every_delimiter_keeps_every_fact_of_its_visit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rename(monkeypatch, vs.ED, ODD_FILE)
    ctx = vs.Ctx(tmp_path)
    _measure(ctx)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    rows = json.loads(ctx.kept(ctx.results["merge"]["rows"]))["v001"]
    assert sorted(r["fact"] for r in rows) == sorted(f["fact"] for k, fs in vs.FACTS.items() if k[0] == ODD_FILE
                                                     for f in fs)  # fmt: skip
    assert {c[1] for r in rows for c in r["cites"]} == {ODD_FILE}, "every row cites the file by its own name"
    filed = vs.rows_filed(ctx)
    assert filed[0][3] == "(Exhibit 1 - p. 1-2)" and "FILE:" not in filed[0][2], "cited by its exhibit, never a FILE"
    assert "Neck pain after a rear-end collision" in filed[0][2] and "Ibuprofen 600 mg" in filed[0][2]


def _odd_form(monkeypatch: pytest.MonkeyPatch) -> None:
    form = {
        **vs.FORM,
        "headings": [ODD_HEADING if h == "Chief Complaint & History" else h for h in vs.FORM["headings"]],
    }
    monkeypatch.setattr(vs, "FORM", form)
    monkeypatch.setattr(vs, "CAT_HEADING", {c: ODD_HEADING if h == "Chief Complaint & History" else h
                                            for c, h in vs.CAT_HEADING.items()})  # fmt: skip
    texts = {k: v.replace(vs.NORTHGATE, ODD_FACILITY) for k, v in vs.TEXTS.items()}
    monkeypatch.setattr(vs, "TEXTS", texts)
    monkeypatch.setattr(vs, "NORTHGATE", ODD_FACILITY)


def test_a_firm_heading_and_a_facility_holding_every_delimiter_reach_the_summary_as_themselves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _odd_form(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    vs.measure_passes(ctx)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    menu = '"Discharge | Follow-up: Plan [as ordered] / Return"'
    assert menu in ctx.briefs[next(k for k in ctx.briefs if k.startswith("write:v001"))], "one quoted heading"
    summary = ctx.results["check"]["rows"][0]["cells"][2]
    assert summary.splitlines()[0] == ODD_HEADING, "the summary opens with the heading, never part of the facility"
    assert ctx.results["revise"]["entry_texts"]["v001"].splitlines()[1] == f"{ODD_FACILITY} | {ODD_HEADING}"
