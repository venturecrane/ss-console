"""Provider groups: the reading agent proposes them with the evidence it saw, code checks each against the pages.

2026-12-10, a proof on three real matters: a code-only merge left seven splits of six kinds and made one wrong
join (a hospital and a pediatric clinic of one system, on the system's phone line). Grouping is judgment, so the
agent proposes and code checks: every evidence string printed on the page it names, no join on a system line,
and no provider name that holds the client's name or is a form's title. Invented providers and pages only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import provider_groups as PG
from packs.law_ca.tests import chron_support as s
from workrunner.api import NeedHelp

FIRST = {
    "SVO notes.pdf": "SVO",
    "Ortho visit.pdf": "Saguaro Valley Orthopedics",
    "Hospital.pdf": "Banner Hospital",
    "Peds.pdf": "Banner Pediatric Clinic",
    "Urgent.pdf": "Banner Urgent Care",
}
PAGES = {
    ("SVO notes.pdf", 1): "SVO. Saguaro Valley Orthopedics (SVO), 4410 N Scottsdale Road. Follow-up visit.",
    ("Ortho visit.pdf", 2): "Saguaro Valley Orthopedics. 4410 N Scottsdale Road. New patient visit.",
    ("Hospital.pdf", 1): "Banner Hospital emergency department. Main line (602) 555-0100.",
    ("Peds.pdf", 1): "Banner Pediatric Clinic. Call (602) 555-0100 for appointments.",
    ("Urgent.pdf", 1): "Banner Urgent Care. (602) 555-0100.",
}


def page_text(file: str, page: int) -> str:
    return PAGES.get((file, page), "")


def text_of(file: str) -> str:
    return " ".join(t for (f, _p), t in PAGES.items() if f == file)


def _member(file: str, page: int, text: str) -> dict[str, Any]:
    return {"file": file, "printed_name": FIRST[file], "evidence": [{"page": page, "text": text, "kind": "name"}]}


def test_initials_join_the_name_spelled_out_on_the_evidence_the_pages_print() -> None:
    proposed = {"groups": [{"name": "Saguaro Valley Orthopedics", "files": [
        _member("SVO notes.pdf", 1, "Saguaro Valley Orthopedics (SVO)"),
        _member("Ortho visit.pdf", 2, "4410 N Scottsdale Road"),
    ]}]}  # fmt: skip
    got, verdicts = PG.checked(proposed, FIRST, page_text, text_of)
    assert got["SVO notes.pdf"] == got["Ortho visit.pdf"] == "Saguaro Valley Orthopedics"
    assert verdicts == [{"name": "Saguaro Valley Orthopedics", "files": ["SVO notes.pdf", "Ortho visit.pdf"],
                         "accepted": True, "why": ""}]  # fmt: skip


def test_evidence_not_printed_on_the_page_it_names_is_refused_and_the_files_stay_apart() -> None:
    proposed = {"groups": [{"name": "Saguaro Valley Orthopedics", "files": [
        _member("SVO notes.pdf", 2, "Saguaro Valley Orthopedics (SVO)"),  # printed on page 1, not page 2
        _member("Ortho visit.pdf", 2, "4410 N Scottsdale Road"),
    ]}]}  # fmt: skip
    got, verdicts = PG.checked(proposed, FIRST, page_text, text_of)
    assert got["SVO notes.pdf"] == "SVO" and got["Ortho visit.pdf"] == "Saguaro Valley Orthopedics"
    assert verdicts[0]["accepted"] is False and "SVO notes.pdf" in verdicts[0]["why"]


def test_a_join_on_a_system_wide_phone_line_is_refused() -> None:
    # The wrong join of the proof: a hospital and a pediatric clinic of one system, on the system's main line.
    proposed = {"groups": [{"name": "Banner Hospital", "files": [
        _member("Hospital.pdf", 1, "(602) 555-0100"), _member("Peds.pdf", 1, "(602) 555-0100"),
    ]}]}  # fmt: skip
    got, verdicts = PG.checked(proposed, FIRST, page_text, text_of)
    assert got["Peds.pdf"] == "Banner Pediatric Clinic"
    assert verdicts[0]["why"] == "joined only by a phone printed on another provider's pages"


def test_a_provider_name_holding_the_clients_name_or_a_forms_title_is_unsafe() -> None:
    client = ["Dana Whitcombe"]
    assert PG.unsafe_names(["Authorization to Release Records", "Whitcombe Dana file", "Mesa PT"], client) == [
        "Authorization to Release Records",
        "Whitcombe Dana file",
    ]


def test_a_form_title_with_the_clients_name_holds_the_job_and_nothing_is_filed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    def titled(kept: dict[str, bytes]) -> dict[str, Any]:
        files = json.loads(kept["groups_in.json"])["files"]
        return {"groups": [{"name": "Release of Information - Dana Whitcombe", "files": [{"file": files[0]["file"]}]},
                           *({"name": f["provider_now"], "files": [{"file": f["file"]}]} for f in files[1:])]}  # fmt: skip

    monkeypatch.setattr(s, "group_answer", titled)
    ctx = s.Ctx(tmp_path)
    step, outcome = s.run(ctx)
    assert step == "group" and isinstance(outcome, NeedHelp) and outcome.stop_code == PG.UNSAFE
    assert "Whitcombe" not in outcome.tried and ctx.effects == []


def test_the_firms_own_exhibit_lists_reach_the_grouping_run_and_a_system_level_group_is_used(
    tmp_path: Path, monkeypatch: Any
) -> None:
    ctx = s.Ctx(tmp_path)
    (tmp_path / "examples").mkdir()
    listed = [["1", "Saguaro Health System - 01-02-2024 - 03-04-2024 (Medical Records)"]]
    (tmp_path / "examples" / "Example chronology.docx").write_bytes(s.short_form_docx([], listed))

    def system(kept: dict[str, bytes]) -> dict[str, Any]:
        shown = json.loads(kept["groups_in.json"])
        assert shown["firm_exhibit_lists"] == [[listed[0][1]]]
        first = {f["file"]: f for f in shown["files"]}
        ortho = [f for f in first if f.startswith("Saguaro")]
        return {"groups": [
            {"name": "Saguaro Health System", "files": [{"file": f, "evidence": [{"page": 1, "text": "Saguaro Valley"}]} for f in ortho]},
            *({"name": f["provider_now"], "files": [{"file": n}]} for n, f in first.items() if n not in ortho),
        ]}  # fmt: skip

    monkeypatch.setattr(s, "group_answer", system)
    assert s.run(ctx)[0] == "file"
    names = [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")]
    assert names[0].startswith("Exhibit 1 - Saguaro Health System - ")
    assert ctx.results["group"]["groups"][0]["accepted"] is True
