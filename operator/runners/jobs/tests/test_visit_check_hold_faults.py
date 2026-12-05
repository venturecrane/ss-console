"""The held faults ``visit_check``'s one repair must be able to fix (2026-12-05).

On a real redo the held flags were citations of pages not among the visit's
(12) and numbers stated on a page outside the visit. The repair request names
the visit's own pages and tells the writer to re-cite to one that states the
statement, or to remove it; code accepts either answer and the flag clears.
A citation or number flag left after the one repair holds the job, and the
hold names the visit and the class, never a word of the record. Every name,
date and value here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

from jobs.medchron import config as config_mod
from jobs.stages import visit_check as V
from jobs_testkit import FIRM_CONFIG
from test_visit_check import EMPTY, FAITHFUL, PACKET_B, Client, Raises, build, build2

MOVED = FAITHFUL.replace("(Exhibit 1 - p. 2)", "(Exhibit 3 - p. 1)")  # the dose cited to another visit's page
OFF = FAITHFUL.replace("HR 92", "HR 118")  # a pulse printed only on another visit's page


def run(d: Path, c: Client) -> tuple[int, dict[str, Any], list[str]]:
    log: list[str] = []
    cfg = config_mod.FirmConfig(path=Path("<test>"), data=dict(FIRM_CONFIG))
    code = V.run(NS(slug_dir=d.parent.parent, unit=NS(unit="u1"), cfg=cfg, log=log.append, doorway=c))
    return code, json.loads((d / V.RECORD).read_text(encoding="utf-8")), log


def off_visit(tmp_path: Path) -> Path:
    d = build2(tmp_path, OFF)
    (d / "visit-packets" / "003.txt").write_text(PACKET_B + "Pulse 118.\n", encoding="utf-8")
    return d


def test_the_repair_request_tells_the_writer_to_re_cite_to_the_visit_or_remove_the_statement(tmp_path: Path) -> None:
    c = Client([EMPTY])
    run(build2(tmp_path, MOVED), c)
    kw = c.calls[0][1]
    system = kw["system"] if isinstance(kw["system"], str) else json.dumps(kw["system"])
    assert "re-cite" in system and "remove the statement" in system
    body = json.loads(kw["messages"][0]["content"])
    assert [p["kind"] for p in body["problems"]] == ["citation"]
    assert {p["id"] for p in body["pages"]} == {"E1-p1", "E1-p2"}, "only the visit's own pages are offered"


def test_a_citation_of_another_visits_page_is_re_cited_to_the_visit_and_clears(tmp_path: Path) -> None:
    fix = {"replace": [{"id": "P2", "t": "Cyclobenzaprine 10 mg was given by mouth.", "pages": ["E1-p2"]}],
           "add": []}  # fmt: skip
    d = build2(tmp_path, MOVED)
    code, rec, _ = run(d, Client([fix]))
    assert code == 0 and rec["accepted"] == 1 and rec["held"] == 0, rec
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert "Cyclobenzaprine 10 mg was given by mouth. (Exhibit 1 - p. 2)" in out


def test_a_statement_no_page_of_the_visit_states_may_be_removed_and_clears(tmp_path: Path) -> None:
    d = build2(tmp_path, MOVED)
    code, rec, _ = run(d, Client([{"replace": [], "add": [], "drop": ["P2"]}]))
    assert code == 0 and rec["removed_unsupported"] == 1 and rec["held"] == 0, rec
    assert "Cyclobenzaprine" not in (d / "merged.md").read_text(encoding="utf-8").split("03/09/2025")[0]


def test_a_paragraph_with_no_held_flag_is_never_dropped(tmp_path: Path) -> None:
    d = build2(tmp_path, MOVED)
    code, rec, _ = run(d, Client([{"replace": [], "add": [], "drop": ["P1"]}, EMPTY]))
    assert code == V.EXIT_HELD and rec["removed_unsupported"] == 0
    assert "Blood pressure" in (d / "merged.md").read_text(encoding="utf-8")


def test_a_number_on_a_page_outside_the_visit_is_corrected_from_the_visits_page_and_clears(tmp_path: Path) -> None:
    fix = {"replace": [{"id": "P1", "t": "Blood pressure was BP 124/88 and HR 92. No loss of consciousness.",
                        "pages": ["E1-p1"]}], "add": []}  # fmt: skip
    d = off_visit(tmp_path)
    code, rec, _ = run(d, Client([fix]))
    assert code == 0 and rec["accepted"] == 1 and rec["held"] == 0, rec
    assert "HR 118" not in (d / "merged.md").read_text(encoding="utf-8")


def test_a_citation_or_number_left_after_the_repair_holds_naming_the_visit_and_class_only(tmp_path: Path) -> None:
    code, rec, log = run(off_visit(tmp_path), Client([EMPTY]))
    assert code == V.EXIT_HELD and rec["held_by_class"] == {"number": 1}, rec
    named = [ln for ln in log if "v001" in ln]
    assert named and "number" in named[0] and "2025-03-04" in named[0], log
    assert not any("118" in ln or "Northgate" in ln for ln in log), "no word or value of the record in the log"


def test_a_file_cited_by_its_own_name_is_the_visits_page_whatever_the_exhibit_map_spells(tmp_path: Path) -> None:
    """The exhibit map spells a file name+ext (``coverage.file_key``): a name that already ends in its extension
    is ``ed-a.pdf.pdf`` there, while another file named ``ed-a`` is ``ed-a.pdf``. A citation of this visit's
    own ``ed-a.pdf`` by name read as the other file's exhibit, and was a false foreign-page flag."""
    entry = FAITHFUL.replace("(Exhibit 1 - p. 2)", "(FILE: ed-a.pdf, p. 2)")
    d = build(tmp_path, merged=entry)
    (d / "exhibit_map.json").write_text(json.dumps({"ed-a.pdf.pdf": 1, "ed-a.pdf": 4, "pt.pdf": 2}), encoding="utf-8")
    units = d.parent.parent / "units"
    units.mkdir()
    (units / "u1.json").write_text(json.dumps([{"id": "f1", "name": "ed-a.pdf", "ext": ".pdf"},
                                               {"id": "f2", "name": "pt", "ext": ".pdf"}]), encoding="utf-8")  # fmt: skip
    code, rec, _ = run(d, Raises())
    assert code == 0 and rec["held"] == 0 and rec["held_by_class"] == {}, rec
