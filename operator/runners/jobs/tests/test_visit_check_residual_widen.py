"""A residual entry's held value its cited page misprints widens to a page of the same request.

2026-12-07: a chronology held at ``visit_check`` on one residual entry (no
visit) whose date its cited page's text layer misprinted; a page two on, in the
same document and the same writer request, printed it cleanly. The writer read
the page image, the check read the text layer, and the code widening covered
only labelled clinical values, so the date went to the repair and then to the
hold. Now a held value off its cited pages widens to the nearest page of the
cited page's own file that the writer's request carried (``visit_check_rules.
near``), read by the same rule as the cited pages. A value no page of that
request prints is never widened: on another document, on a far page of the
same document in another request, or on no page at all, it still holds.

Every value here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

from jobs.medchron import config as config_mod
from jobs.stages import visit_check as V
from jobs_testkit import FIRM_CONFIG

UNIT = "u1"
#: One writer request (a residual window) over three pages of one file. The text
#: layer of p. 107 misprints the month; p. 109 prints the date as written.
WINDOW = (
    "=== FILE: records.pdf (fileId f3) ===\n"
    "[p.107]\nImaging referral. Date 06/12/2025. Lumbar spine, two views.\n"
    "[p.108]\nInsurance authorization form, page two of three.\n"
    "[p.109]\nReferral date: 05/12/2025. Ordering physician signature on file.\n"
)
#: Another request over a far page of the same file.
FAR = "=== FILE: records.pdf (fileId f3) ===\n[p.140]\nBilling summary for 05/19/2025.\n"
#: Another document.
OTHER = "=== FILE: other.pdf (fileId f4) ===\n[p.5]\nAppointment card for 05/26/2025.\n"
ENTRY = "05/12/2025\nRecords Office | History\n\nAn imaging referral was written on {date}. (Exhibit 3 - p. 107)\n"


class Client:
    """The doorway's shape. Each reply leaves the entry as it is (a rejected repair)."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    def call(self, stage: str, **kw: Any) -> NS:
        self.calls.append(stage)
        return NS(text=json.dumps({"replace": [], "add": []}), stop_reason="end_turn")


def build(tmp_path: Path, date: str) -> Path:
    d = tmp_path / "slug" / "runs" / UNIT
    (d / "visit-packets").mkdir(parents=True)
    rows = []
    for i, text in enumerate((WINDOW, FAR, OTHER), 1):
        (d / "visit-packets" / f"{i:03d}.txt").write_text(text, encoding="utf-8")
        rows.append({"i": i, "kind": "residual", "vid": "", "file": f"visit-packets/{i:03d}.txt"})
    (d / "visits.json").write_text(json.dumps({"form": "visit_first", "packets": rows, "visits": []}), encoding="utf-8")
    (d / "exhibit_map.json").write_text(json.dumps({"records.pdf": 3, "other.pdf": 4}), encoding="utf-8")
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    (d / "merged.md").write_text("", encoding="utf-8")
    (d / "entries.md").write_text(ENTRY.format(date=date), encoding="utf-8")
    return d


def sr(d: Path, client: Client) -> NS:
    cfg = config_mod.FirmConfig(path=Path("<test>"), data=dict(FIRM_CONFIG))
    return NS(slug_dir=d.parent.parent, unit=NS(unit=UNIT), cfg=cfg, log=lambda _m: None, doorway=client)


def test_a_date_its_cited_page_misprints_widens_to_a_page_of_the_same_request(tmp_path: Path) -> None:
    """The incident: the date is on p. 109 of the same request, so the citation
    widens to "p. 107, 109" at $0, no repair asked, and that is what is delivered."""
    d = build(tmp_path, "05/12/2025")
    c = Client()
    assert V.run(sr(d, c)) == 0
    assert c.calls == []
    out = (d / "entries.md").read_text(encoding="utf-8")
    assert "on 05/12/2025. (Exhibit 3 - p. 107, 109)" in out
    row = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert row["widened"] == 1 and row["residual_held"] == 0 and row["fabrication_left"] == 0


def test_a_date_on_no_page_of_the_document_still_holds(tmp_path: Path) -> None:
    """Printed on no page at all: asked of the repair, and left, it holds."""
    d = build(tmp_path, "05/13/2025")
    assert V.run(sr(d, Client())) == V.EXIT_HELD
    assert json.loads((d / V.RECORD).read_text(encoding="utf-8"))["residual_held"] == 1


def test_a_date_only_another_document_prints_still_holds(tmp_path: Path) -> None:
    """05/26/2025 is printed, but only in another document: never widened to it."""
    d = build(tmp_path, "05/26/2025")
    assert V.run(sr(d, Client())) == V.EXIT_HELD
    assert "(Exhibit 3 - p. 107)" in (d / "entries.md").read_text(encoding="utf-8")


def test_a_date_on_a_far_page_of_the_same_document_outside_the_request_still_holds(tmp_path: Path) -> None:
    """05/19/2025 is printed in the same file, on p. 140, which another request
    carried: the writer was never given it with p. 107, so it is never widened to."""
    d = build(tmp_path, "05/19/2025")
    assert V.run(sr(d, Client())) == V.EXIT_HELD
    assert "p. 140" not in (d / "entries.md").read_text(encoding="utf-8")


def test_the_widening_reads_the_page_as_the_cited_check_does_not_fused(tmp_path: Path) -> None:
    """A held value is matched as printed: digits run together on a page in the
    request ("Ref 0512 2025") are no date, and the entry holds."""
    d = build(tmp_path, "05/12/2025")
    window = WINDOW.replace("Referral date: 05/12/2025.", "Ref 0512 2025.")
    (d / "visit-packets" / "001.txt").write_text(window, encoding="utf-8")
    assert V.run(sr(d, Client())) == V.EXIT_HELD


def test_the_widened_date_is_nearest_the_cited_page() -> None:
    """Two pages of the request print it: the nearer one is named."""
    from jobs.stages.visit_check_rules import fabrication

    pages = {(3, 101): "Date 05/12/2025.", (3, 107): "Date 06/12/2025.", (3, 109): "Seen 05/12/2025."}
    reach = {k: set(pages) for k in pages}
    para = "A referral was written on 05/12/2025. (Exhibit 3 - p. 107)"
    got = fabrication([para], pages, bare=False, reach=reach)
    assert [p["widen_to"] for p in got] == [[(3, 109)]]
    assert [p["widen_to"] for p in fabrication([para], pages, bare=False)] == [None]


def test_a_request_of_two_files_widens_only_within_the_cited_file() -> None:
    """A visit's packet carries prints of several files: another file's page in
    the same request is never a page of the cited document."""
    from jobs.stages.visit_check_rules import fabrication

    pages = {(3, 107): "Date 06/12/2025.", (4, 2): "Seen 05/12/2025."}
    reach = {k: set(pages) for k in pages}
    para = "A referral was written on 05/12/2025. (Exhibit 3 - p. 107)"
    assert [p["widen_to"] for p in fabrication([para], pages, bare=False, reach=reach)] == [None]


def test_an_age_a_nearby_page_prints_by_chance_still_holds() -> None:
    """Review finding, 2026-12-07: an age is one short number. A page of the same
    request that prints "45" as a pulse does not support "45-year-old"."""
    from jobs.stages.visit_check_rules import fabrication

    pages = {(3, 107): "The patient is a 54-year-old man.", (3, 109): "Pulse 45. Seen at 8:00."}
    reach = {k: set(pages) for k in pages}
    para = "The patient, a 45-year-old man, was referred. (Exhibit 3 - p. 107)"
    got = fabrication([para], pages, bare=False, reach=reach)
    assert got and all(p["widen_to"] is None for p in got)


def test_a_visit_packet_sharing_the_cited_page_lends_no_reach(tmp_path: Path) -> None:
    """Review finding, 2026-12-07: a page can sit in a visit's packet and in the
    residual window. Only the residual writer's own request is its reach."""
    d = build(tmp_path, "05/19/2025")
    visit = WINDOW + "[p.140]\nBilling summary for 05/19/2025.\n"
    (d / "visit-packets" / "004.txt").write_text(visit, encoding="utf-8")
    doc = json.loads((d / "visits.json").read_text(encoding="utf-8"))
    doc["packets"].append({"i": 4, "kind": "visit", "vid": "v1", "file": "visit-packets/004.txt"})
    doc["visits"].append({"vid": "v1", "date": "2025-05-01", "facility": "Records Office"})
    (d / "visits.json").write_text(json.dumps(doc), encoding="utf-8")
    exhibit = json.loads((d / "exhibit_map.json").read_text(encoding="utf-8"))
    every = V.visit_pages(d, doc, exhibit)[V.RESIDUAL]
    assert (3, 140) not in every.reach[(3, 107)]
