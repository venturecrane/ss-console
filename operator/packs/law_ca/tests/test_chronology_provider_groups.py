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
from records_contract import exhibits as EX
from document_deliverables.runs.api import NeedHelp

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
    assert verdicts[0] == {"name": "Saguaro Valley Orthopedics", "files": ["SVO notes.pdf"], "accepted": False,
                           "why": "evidence not printed on the page it names"}  # fmt: skip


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


def test_a_provider_sharing_one_word_with_a_clients_name_is_not_unsafe_but_the_person_is() -> None:
    # A saint's name or a surname shared with a client is a provider's own name; the client named as a person
    # (first name with last name, either order, a middle name between) is not. Invented names throughout.
    client = ["Theresa Q Lindqvist", "Lindqvist, Bernard", "Okafor Theresa"]
    names = [
        "St. Theresa Medical Center",
        "St. Bernard Hospital",
        "Lindqvist Chiropractic",
        "Okafor Spine Institute",
        "Bernard Lindqvist records",
        "Okafor, Theresa J intake",
        "Desert Ridge Imaging",
    ]
    assert PG.unsafe_names(names, client) == ["Bernard Lindqvist records", "Okafor, Theresa J intake"]


def test_a_provider_name_that_is_only_the_clients_surname_is_unsafe() -> None:
    # The patient's own surname lifted from a header as the provider: alone, titled, or with an initial. A surname
    # with a facility word beside it is a provider's own name. Invented names throughout.
    client = ["Priya Vandermeer", "Lucas Oyelaran-Brandt"]
    names = [
        "Vandermeer",
        "Mrs. Vandermeer",
        "Vandermeer, P.",
        "Dr Oyelaran-Brandt",
        "Vandermeer Orthopedics",
        "Oyelaran Imaging",
        "Brandt",
    ]
    assert PG.unsafe_names(names, client) == ["Vandermeer", "Mrs. Vandermeer", "Vandermeer, P.", "Dr Oyelaran-Brandt"]


def test_a_form_title_with_the_clients_name_holds_the_task_and_nothing_is_filed(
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


def test_the_firms_own_exhibit_lists_set_the_level_the_grouping_run_is_given(tmp_path: Path, monkeypatch: Any) -> None:
    ctx = s.Ctx(tmp_path)
    (tmp_path / "examples").mkdir()
    rows = [[str(n), f"Clinic {c} - 01-02-2024 - 03-04-2024 (Medical Records)"] for n, c in enumerate("ABCDEF", 1)]
    (tmp_path / "examples" / "Example chronology.docx").write_bytes(s.short_form_docx([], rows))
    seen: list[dict[str, Any]] = []
    real = s.group_answer

    def spy(kept: dict[str, bytes]) -> dict[str, Any]:
        seen.append(json.loads(kept["groups_in.json"]))
        return real(kept)

    monkeypatch.setattr(s, "group_answer", spy)
    assert s.run(ctx)[0] == "file"
    assert seen[0]["firm_exhibit_lists"] == [[r[1] for r in rows]] and seen[0]["group_level"] == "facility"
    assert ctx.results["group"]["level"] == {"level": "facility", "lists": 1, "system_rows": 0, "facility_rows": 6}


# -- the proof at f92c81489 on 299009 and 299008 (2026-12-10) ----------------------------------------------------

COMPANY = {"A.pdf": "Desert Imaging, Inc.", "B.pdf": "Desert Imaging, Inc."}  # code merged "Inc." and "Inc"
COMPANY_PAGES = {
    ("A.pdf", 1): "Desert Imaging, Inc. MRI report. 12 S Elm Street.",
    ("B.pdf", 1): "Desert Imaging, Inc CT report. "
    + "Findings unremarkable. " * 20
    + "Read at Saguaro Radiology Partners, 500 N Oak Street.",  # the reading group's own address beside it
}


def _cp(file: str, page: int) -> str:
    return COMPANY_PAGES.get((file, page), "")


def _ct(file: str) -> str:
    return " ".join(t for (f, _p), t in COMPANY_PAGES.items() if f == file)


def test_codes_merge_is_a_floor_the_agent_cannot_split_without_two_providers_printed() -> None:
    split = {"groups": [{"name": "Desert Imaging, Inc.", "files": [{"file": "A.pdf"}]},
                        {"name": "Desert Imaging, Inc", "files": [{"file": "B.pdf"}]}]}  # fmt: skip
    got, verdicts = PG.checked(split, COMPANY, _cp, _ct)
    assert got["A.pdf"] == got["B.pdf"] and verdicts[-1]["why"].startswith("code's merge kept")
    printed = {"groups": [
        {"name": "Desert Imaging, Inc.", "files": [{"file": "A.pdf", "evidence": [{"page": 1, "text": "Desert Imaging, Inc. MRI"}]}]},
        {"name": "Saguaro Radiology Partners", "files": [{"file": "B.pdf", "evidence": [{"page": 1, "text": "Read at Saguaro Radiology Partners"}]}]},
    ]}  # fmt: skip
    got, _v = PG.checked(printed, COMPANY, _cp, _ct)
    assert got == {"A.pdf": "Desert Imaging, Inc.", "B.pdf": "Saguaro Radiology Partners"}


def test_a_name_taken_from_a_file_name_is_refused_and_code_keeps_a_printed_one() -> None:
    first = {"SCAN_0042 Study 2024-03-01.pdf": "Desert Imaging"}
    pages = {"SCAN_0042 Study 2024-03-01.pdf": "Desert Imaging. Lumbar MRI."}
    renamed = {"groups": [{"name": "SCAN_0042 Study", "files": [{"file": "SCAN_0042 Study 2024-03-01.pdf"}]}]}
    got, verdicts = PG.checked(renamed, first, lambda f, p: pages.get(f, ""), lambda f: pages.get(f, ""))
    assert got == first and verdicts[0]["why"] == "its name is not printed on its files' pages"
    # code's own first pass named it from the file: no page prints it, so it is not a provider name either
    unprinted = {"SCAN_0042 Study 2024-03-01.pdf": "Scan 0042 Study"}
    assert PG.settled_names(unprinted, unprinted, lambda f: pages.get(f, "")) == {
        "SCAN_0042 Study 2024-03-01.pdf": "Unattributed Records"
    }


def test_an_agent_named_group_is_dated_from_the_visits_in_its_files() -> None:
    from packs.law_ca.chronology import exhibits

    entries = [
        {"id": "x1", "provider": "Clinic X", "date": None, "cites": [{"file": "X Notes.pdf", "page": 1}]},
        {"id": "x2", "provider": "Clinic X", "date": "2025-02-01", "cites": [{"file": "X Old.pdf", "page": 1}]},
    ]
    rows = [{"entries": ["x1"], "date": None, "cites": entries[0]["cites"]}]
    agent = {"X Notes.pdf": "Clinic X Medical Group"}
    (planned,) = exhibits.plan(rows, entries, {}, agent, None, {"X Notes.pdf": "Clinic X"})
    assert planned["provider"] == "Clinic X Medical Group" and planned["dates"] == ["2025-02-01"]


def test_code_never_merges_on_a_phone_printed_across_providers() -> None:
    from packs.law_ca.chronology import provider_merge as PM

    names = ["Banner Hospital", "Banner Pediatric Clinic", "Banner Urgent Care"]
    files = {n: [f"{n}.pdf"] for n in names}
    printed = {f"{n}.pdf": f"{n}. Main line (602) 555-0100." for n in names}
    into, merged = PM.merges(names, files, printed.get)
    assert into == {n: n for n in names} and merged == []
    two = {k: v for k, v in printed.items() if "Urgent" not in k}  # only two providers print it: a shared office
    into, _m = PM.merges(names[:2], {n: files[n] for n in names[:2]}, two.get)
    assert into["Banner Pediatric Clinic"] == into["Banner Hospital"]


def test_an_unsafe_name_from_codes_first_pass_holds_the_task_too(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    for e in ctx.results["measure"]["entries"]:
        e["provider"] = "HIPAA Authorization"  # every visit names a form's title as its provider
    step, outcome = s.run(ctx)
    assert step == "group" and isinstance(outcome, NeedHelp) and outcome.stop_code == PG.UNSAFE and ctx.effects == []


def test_the_level_is_counted_from_every_exhibit_list_and_system_unless_clearly_facility() -> None:
    facility = [[f"Clinic {n} - 01-02-2024 (Medical Records)" for n in "ABC"], ["Imaging D - 01-02-2024 (x)",
                "PT E - 01-02-2024 (x)", "Hospital F - 01-02-2024 (x)"]]  # fmt: skip
    assert PG.level_of(facility) == {"level": "facility", "lists": 2, "system_rows": 0, "facility_rows": 6}
    assert PG.level_of(facility[:1])["level"] == "system"  # too few rows to tell
    mixed = [*facility, ["Banner Health - 01-02-2024 (x)", "Honor Health - 01-02-2024 (x)"]]
    assert PG.level_of(mixed) == {"level": "system", "lists": 3, "system_rows": 2, "facility_rows": 6}


def test_the_group_step_records_the_level_and_its_counts(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx)[0] == "file"
    assert ctx.results["group"]["level"] == {"level": "system", "lists": 0, "system_rows": 0, "facility_rows": 0}
    assert json.loads(ctx.given["group"]["groups_in.json"])["group_level"] == "system"


# -- the rerun at 00b92b614 (2026-12-10) ------------------------------------------------------------------------

LOOSE = {"Clinic C.pdf": "Clinic C", "U1.pdf": "Unattributed Records", "U2.pdf": "Unattributed Records"}
LOOSE_PAGES = {
    ("Clinic C.pdf", 1): "Clinic C, 12 W Elm Street.",
    ("U1.pdf", 1): "Follow-up. Clinic C, 12 W Elm Street.",
    ("U2.pdf", 1): "A page no provider heads.",
}


def _lp(file: str, page: int) -> str:
    return LOOSE_PAGES.get((file, page), "")


def _lt(file: str) -> str:
    return " ".join(t for (f, _p), t in LOOSE_PAGES.items() if f == file)


def test_unattributed_records_is_never_a_floor() -> None:
    # One matter went from 7 exhibits to 6: an accepted agent group was undone because two unattributed files
    # were taken for a group code had made.
    proposed = {"groups": [{"name": "Clinic C", "files": [
        {"file": "Clinic C.pdf", "evidence": [{"page": 1, "text": "Clinic C, 12 W Elm Street"}]},
        {"file": "U1.pdf", "evidence": [{"page": 1, "text": "Clinic C, 12 W Elm Street"}]},
    ]}]}  # fmt: skip
    got, _v = PG.checked(proposed, LOOSE, _lp, _lt)
    assert got == {"Clinic C.pdf": "Clinic C", "U1.pdf": "Clinic C", "U2.pdf": "Unattributed Records"}


def test_one_unverifiable_member_is_refused_alone_and_the_rest_of_the_group_stands() -> None:
    first = {"A.pdf": "Clinic C", "B.pdf": "Clinic C West", "Z.pdf": "Zed Imaging"}
    pages = {("A.pdf", 1): "Clinic C letterhead. 12 W Elm Street.", ("B.pdf", 1): "Clinic C West, 12 W Elm Street.",
             ("Z.pdf", 1): "Zed Imaging report."}  # fmt: skip
    proposed = {"groups": [{"name": "Clinic C", "files": [
        {"file": "A.pdf", "evidence": [{"page": 1, "text": "12 W Elm Street"}]},
        {"file": "B.pdf", "evidence": [{"page": 1, "text": "12 W Elm Street"}]},
        {"file": "Z.pdf", "evidence": [{"page": 1, "text": "Clinic C, 12 W Elm Street"}]},  # not on Z's page
    ]}]}  # fmt: skip
    got, verdicts = PG.checked(proposed, first, lambda f, p: pages.get((f, p), ""),
                               lambda f: " ".join(t for (g, _p), t in pages.items() if g == f))  # fmt: skip
    assert got == {"A.pdf": "Clinic C", "B.pdf": "Clinic C", "Z.pdf": "Zed Imaging"}
    assert {"name": "Clinic C", "files": ["Z.pdf"], "accepted": False,
            "why": "evidence not printed on the page it names"} in verdicts  # fmt: skip


def test_a_name_on_a_page_label_counts_for_an_image_only_file(tmp_path: Path, monkeypatch: Any) -> None:
    # A chiropractor's name was on two page labels and nowhere in the page text: the check read the text alone.
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    for e in ctx.results["measure"]["entries"]:  # code's first pass names no provider for the file
        if any(c["file"] == "Palo_Verde_PT_Records.pdf" for c in e["cites"]):
            e["provider"] = ""
    pt = [k for k in ctx.results["labels"]["labels"] if k.startswith("Palo_Verde_PT_Records.pdf#")]
    for k in pt[:2]:
        ctx.results["labels"]["labels"][k]["facility"] = "Desert Spine Chiropractic"
    real = s.group_answer

    def renamed(kept: dict[str, bytes]) -> dict[str, Any]:
        got = real(kept)
        for g in got["groups"]:
            if any(f["file"] == "Palo_Verde_PT_Records.pdf" for f in g["files"]):
                g["name"] = "Desert Spine Chiropractic"
        return got

    monkeypatch.setattr(s, "group_answer", renamed)
    assert s.run(ctx)[0] == "file"
    group = ctx.results["group"]
    # The label counts as printed evidence: the agent's name passes its check. The title is code's (rerun 9: the
    # agent never sets one): the name read on the file printed on the most of its pages.
    assert any(v["name"] == "Desert Spine Chiropractic" and v["accepted"] for v in group["groups"])
    assert group["file_provider"]["Palo_Verde_PT_Records.pdf"] == "PALO VERDE PHYSICAL THERAPY"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "One exhibit per health system, the level the firm's own exhibit lists use (0 lists" in notes


# -- the rerun at 3fb2ff27c (2026-12-10) ------------------------------------------------------------------------
#
# One matter's exhibit 3 was titled with a release-of-information vendor's banner: since 3fb2ff27c the name check read
# every page of a file, its cover and certification pages too, so a name printed only there passed.

COVER = {("UC.pdf", 1): "SwiftCopy Records Release Services. Certification of records.",
         ("UC.pdf", 2): "Desert Urgent Care visit note. Assessment: sprain."}  # fmt: skip


def _clinical(file: str) -> str:
    return COVER.get((file, 2), "")  # page 2 is the visit; page 1 the vendor's cover


def _anywhere(file: str) -> str:
    return " ".join(t for (f, _p), t in COVER.items() if f == file)


def test_a_copy_vendors_banner_is_not_a_provider_name() -> None:
    first = {"UC.pdf": "Desert Urgent Care"}
    proposed = {"groups": [{"name": "SwiftCopy Records Release Services", "files": [{"file": "UC.pdf"}]}]}
    got, verdicts = PG.checked(proposed, first, lambda f, p: COVER.get((f, p), ""), _clinical)
    assert got == first and verdicts[0]["why"] == "its name is not printed on its files' pages"
    assert PG.not_clinical(first, _clinical, _anywhere) == []
    assert PG.not_clinical({"UC.pdf": "SwiftCopy Records Release Services"}, _clinical, _anywhere) == [
        "SwiftCopy Records Release Services"
    ]  # code's own title from the banner: the job holds


def test_a_name_on_the_vendors_cover_alone_holds_the_task(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    file = "Palo_Verde_PT_Records.pdf"
    # a cover page no visit holds and no row cites, its label the vendor's banner
    ctx.results["labels"]["labels"][f"{file}#99"] = {"page": 99, "facility": "SwiftCopy Records Release Services"}
    for e in ctx.results["measure"]["entries"]:
        if any(c["file"] == file for c in e["cites"]):
            e["provider"] = "SwiftCopy Records Release Services"
    step, outcome = s.run(ctx)
    assert step == "group" and isinstance(outcome, NeedHelp) and outcome.stop_code == PG.NOT_CLINICAL
    assert ctx.effects == []


def test_a_visit_citing_a_page_outside_its_row_still_composes_and_files(tmp_path: Path) -> None:
    # One matter was held layout_refused on a Medical Summary row: an exhibit now holds every page of its files, so a
    # page an entry cites outside its row's citations was kept as an exhibit citation the check never allows.
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="exhibits")[0] == "exhibits"
    m = ctx.results["measure"]
    vid = m["entries"][0]["id"]
    # Ortho notes p. 4 is in Exhibit 1 (every page of the file) but not among this visit's row citations.
    m["entry_texts"][vid] = m["entry_texts"][vid].replace(
        "(FILE: Saguaro_Valley_Imaging.pdf, p. 1-2)",
        "(FILE: Saguaro_Valley_Imaging.pdf, p. 1-2) (FILE: Saguaro_Valley_Ortho_Notes.pdf, p. 4)",
        1,
    )
    step, outcome = s.run(ctx)
    assert step == "file", outcome


# -- the seat rerun at 17d78af9f (2026-12-10) -------------------------------------------------------------------


def test_a_name_stamped_across_several_providers_files_is_a_vendor_and_a_clinic_is_not() -> None:
    # One matter's exhibit 3: a release-of-information vendor's banner, on 12 of its file's 25 cited pages, so "only on
    # non-clinical pages" was a false premise. A stamp is a property of the vendor: it is on the files of several
    # providers. A clinic's own name across its own files, and named once in another's note, is not one.
    first = {"UC.pdf": "Desert Urgent Care", "PT.pdf": "Mesa PT", "ER.pdf": "Valley ER"}
    pages = {
        **{("UC.pdf", n): f"Desert Urgent Care visit note {n}. ROI Global Service Area" for n in (1, 2, 3, 4)},
        **{("PT.pdf", n): f"Mesa PT session {n}." + (" ROI Global Service Area" if n < 3 else "") for n in (1, 2, 3, 4)},
        **{("ER.pdf", n): f"Valley ER chart {n}." + (" Seen first at Desert Urgent Care." if n == 1 else "") for n in (1, 2, 3, 4, 5)},
    }  # fmt: skip
    pages_of = {"UC.pdf": [1, 2, 3, 4], "PT.pdf": [1, 2, 3, 4], "ER.pdf": [1, 2, 3, 4, 5]}
    measured = PG.vendors(
        ["ROI Global Service Area", "Desert Urgent Care"], first, pages_of, lambda f, p: pages.get((f, p), "")
    )
    assert measured["ROI Global Service Area"] == {"providers": 2, "files": 2}
    assert PG.stamps(measured) == {"ROI Global Service Area"}  # the clinic: one other provider's page, under a quarter


def test_the_agents_vendor_title_falls_back_to_codes_name_whoever_proposed_it(tmp_path: Path, monkeypatch: Any) -> None:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    labels = ctx.results["labels"]["labels"]
    for k in [k for k in labels if k.startswith(("Palo_Verde_PT_Records.pdf#", "Saguaro_Valley_Ortho_Notes.pdf#"))]:
        labels[k]["facility"] = "ROI Global Service Area"  # the copy vendor's banner on both providers' pages
    real = s.group_answer

    def renamed(kept: dict[str, bytes]) -> dict[str, Any]:
        got = real(kept)
        for g in got["groups"]:
            if any(f["file"] == "Palo_Verde_PT_Records.pdf" for f in g["files"]):
                g["name"] = "ROI Global Service Area"
        return got

    monkeypatch.setattr(s, "group_answer", renamed)
    assert s.run(ctx)[0] == "file"
    got = ctx.results["group"]
    assert got["file_provider"]["Palo_Verde_PT_Records.pdf"] == got["file_first"]["Palo_Verde_PT_Records.pdf"]
    assert got["vendors"]["ROI Global Service Area"]["providers"] == 2


def test_a_provider_already_joined_to_one_side_is_not_a_third_provider_for_the_phone_veto() -> None:
    # 299008: SMIC-California-Tele, joined to SMIC-Fairbrook by address, prints the phone SMIC-Fairbrook shares with
    # the full name; the veto counted it as a third provider and the neurology center split 18 + 15.
    from packs.law_ca.chronology import provider_merge as PM

    names = ["Summit Motion & Injury Center", "SMIC-Fairbrook", "SMIC-California-Tele", "Valley Lab"]
    files = {n: [f"{n}.pdf"] for n in names}
    printed = {
        "Summit Motion & Injury Center.pdf": "Summit Motion & Injury Center. (925) 555-0142.",
        "SMIC-Fairbrook.pdf": "SMIC Concord, 1800 Willow Pass Road. (925) 555-0142.",
        "SMIC-California-Tele.pdf": "SMIC telehealth, 1800 Willow Pass Road. (925) 555-0142.",
        "Valley Lab.pdf": "Valley Lab results. (925) 555-0999.",
    }
    into, _merged = PM.merges(names, files, printed.get)
    assert len({into[n] for n in names[:3]}) == 1 and into["Valley Lab"] == "Valley Lab"


def test_a_name_on_a_visit_page_label_no_row_cites_still_counts(tmp_path: Path, monkeypatch: Any) -> None:
    # One matter's chiropractor at 04bca04a6: one cited page of fifteen, its name on page labels of others in its
    # visits; narrowing the check to cited pages sent it back to Unattributed Records.
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="cite")[0] == "cite"
    file = "Palo_Verde_PT_Records.pdf"
    for e in ctx.results["measure"]["entries"]:  # One matter's shape: code's first pass names no provider for it
        if any(c["file"] == file for c in e["cites"]):
            e["provider"] = ""
    ctx.results["labels"]["labels"][f"{file}#98"] = {"page": 98, "facility": "Desert Spine Chiropractic"}
    visit = next(v for v in ctx.results["visits"]["visits"] if any(p[0] == file for p in v["pages"]))
    visit["pages"].append([file, 98])
    real = s.group_answer

    def renamed(kept: dict[str, bytes]) -> dict[str, Any]:
        got = real(kept)
        for g in got["groups"]:
            if any(f["file"] == file for f in g["files"]):
                g["name"] = "Desert Spine Chiropractic"
        return got

    monkeypatch.setattr(s, "group_answer", renamed)
    assert s.run(ctx)[0] == "file"
    group = ctx.results["group"]
    assert any(v["name"] == "Desert Spine Chiropractic" and v["accepted"] for v in group["groups"])
    assert group["file_provider"][file] != EX.UNATTRIBUTED  # titled by code from what its pages print


# -- the burden of evidence is on the name that overrides (seat probe at 2cd12a7fe, 2026-12-10) -----------------

#: One matter's shape: a records vendor's banner on 14 of its file's 25 pages, no address or phone of its own; the
#: clinic's name and address printed on its care pages.
BANNER = "Copyline Release Services"
CLINIC_PAGES = {
    n: (f"{BANNER} " if n <= 14 else "")
    + (f"Sun Valley Urgent Care, 300 E Broad Street. Visit note {n}." if n % 5 == 1 else f"Visit note {n}.")
    for n in range(1, 26)
}  # fmt: skip


def test_a_banner_with_no_address_of_its_own_never_displaces_a_clinic_printed_on_its_care_pages() -> None:
    first = {"UC.pdf": "Sun Valley Urgent Care"}
    text = " ".join(CLINIC_PAGES.values())
    proposed = {"groups": [{"name": BANNER, "files": [{"file": "UC.pdf"}]}]}
    got, verdicts = PG.checked(proposed, first, lambda f, p: CLINIC_PAGES.get(p, ""), lambda f: text)
    assert got == first
    assert verdicts[0]["accepted"] is False and verdicts[0]["why"].startswith("retitles Sun Valley Urgent Care")


def test_a_rename_with_its_own_printed_address_replaces_a_department_name() -> None:
    first = {"Rad.pdf": "Radiology Department"}
    text = "Radiology Department report. " + "Findings unremarkable. " * 20 + "Mesa Imaging Center, 77 W Pine Avenue."
    proposed = {"groups": [{"name": "Mesa Imaging Center", "files": [{"file": "Rad.pdf"}]}]}
    got, verdicts = PG.checked(proposed, first, lambda f, p: text, lambda f: text)
    assert got == {"Rad.pdf": "Mesa Imaging Center"} and verdicts[0]["accepted"] is True


def test_a_rename_of_a_file_code_could_not_name_stands_on_its_printed_name() -> None:
    first = {"Chiro.pdf": "Unattributed Records"}
    text = "Desert Spine Chiropractic. Adjustment, lumbar."
    proposed = {"groups": [{"name": "Desert Spine Chiropractic", "files": [{"file": "Chiro.pdf"}]}]}
    got, _v = PG.checked(proposed, first, lambda f, p: text, lambda f: text)
    assert got == {"Chiro.pdf": "Desert Spine Chiropractic"}


def test_an_agent_split_of_codes_merge_needs_different_addresses_beside_each_part() -> None:
    # 299008: code merged all 33 neurology files on name, address and phone; the agent proposed its two spellings
    # as two groups and both were accepted (28 + 5). One provider at one address is no split.
    first = {f"N{n}.pdf": "Summit Motion & Injury Center" for n in range(1, 5)}
    pages = {f"N{n}.pdf": ("Summit Motion & Injury Center" if n < 3 else "Summit Motion and Injury Ctr")
             + ", 1800 Willow Pass Road. (925) 555-0142. Visit note." for n in range(1, 5)}  # fmt: skip
    split = {"groups": [
        {"name": "Summit Motion & Injury Center", "files": [
            {"file": f"N{n}.pdf", "evidence": [{"page": 1, "text": "1800 Willow Pass Road"}]} for n in (1, 2)]},
        {"name": "Summit Motion and Injury Ctr", "files": [
            {"file": f"N{n}.pdf", "evidence": [{"page": 1, "text": "1800 Willow Pass Road"}]} for n in (3, 4)]},
    ]}  # fmt: skip
    got, verdicts = PG.checked(split, first, lambda f, p: pages.get(f, ""), lambda f: pages.get(f, ""))
    assert set(got.values()) == {"Summit Motion & Injury Center"}
    assert verdicts[-1]["why"].startswith("code's merge kept: no address or phone printed beside each part")


def _with_copy_name(tmp_path: Path, duplicate: bool) -> s.Ctx:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx, until="measure")[0] == "measure"
    if duplicate:  # the layout recorded "(1)" as the same bytes as the listed imaging file
        kept = next(f for f in ctx.results["pages"]["inventory"] if f["file"] == "Saguaro_Valley_Imaging.pdf")
        kept["file_id"] = kept.get("file_id") or "img-1"
        ctx.results["pages"]["duplicates"] = [*ctx.results["pages"]["duplicates"],
                                              {"file": "Saguaro_Valley_Imaging (1).pdf", "file_id": "dup-1",
                                               "duplicate_of": kept["file_id"]}]  # fmt: skip
    m = ctx.results["measure"]
    vid = m["entries"][0]["id"]
    m["entry_texts"][vid] = m["entry_texts"][vid].replace(
        "Saguaro_Valley_Imaging.pdf", "Saguaro_Valley_Imaging (1).pdf"
    )
    assert s.run(ctx)[0] == "file"
    return ctx


def test_a_recorded_duplicates_name_is_cited_as_its_listed_file(tmp_path: Path) -> None:
    # One matter's row 184 cited "(FILE: <name> (1).pdf, p. ...)" in all ten paragraphs, a file no step after cite held.
    cited = _with_copy_name(tmp_path, duplicate=True).results["cite"]
    assert cited["file_alias"] == {"Saguaro_Valley_Imaging (1).pdf": "Saguaro_Valley_Imaging.pdf"}
    assert cited["dropped"] == []


def test_a_copy_name_that_is_not_a_recorded_duplicate_is_never_mapped_by_its_name(tmp_path: Path) -> None:
    # "X (1).pdf" may be a second, different file a pull renamed: mapped by name, its citations would land on X's
    # pages. Not proven the same bytes, the row is dropped and named, never mapped.
    ctx = _with_copy_name(tmp_path, duplicate=False)
    cited = ctx.results["cite"]
    assert cited["file_alias"] == {}
    assert [(d["file"], d["why"]) for d in cited["dropped"]] == [
        ("Saguaro_Valley_Imaging (1).pdf", "cites_file_not_in_records")
    ]
    assert cited["not_written"]  # the dropped visit is named in the review notes


# -- a stored name's double space (row 184 of one chronology, 2026-12-10) ----------------------------------------------

STORED = "Mesa Neuro  2-03-26 (1).pdf"  # as the pull stored it: two spaces
TYPED = "Mesa Neuro 2-03-26 (1).pdf"  # as a citation was written: one


def test_a_citation_with_one_space_resolves_to_the_stored_name_with_two_and_cites_its_exhibit_pages() -> None:
    from packs.law_ca.chronology import cite_files, compose_content as CN

    planned = {"inventory": [{"file": STORED, "file_id": "f9"}], "duplicates": []}
    rows = [{"entries": ["v1"], "cites": [{"file": STORED, "page": 2}]}]
    entries = [{"id": "v1", "cites": [{"file": STORED, "page": 2}]}]
    texts = {"v1": f"Exam: reflexes normal. (FILE: {TYPED}, p. 2)"}
    kept, _fixed, alias, dropped = cite_files.hold_to_records(rows, entries, texts, planned)
    assert kept == rows and dropped == [] and alias == {TYPED: STORED}
    from packs.law_ca.chronology import entry_parts as EP

    parts = cite_files.mapped_parts(EP.Parts("", "", [EP.Section("Exam", [EP.Para(EP.segments(texts["v1"]))])]), alias)
    para = parts.sections[0].paras[0]
    assert CN.exhibit_cites(para, {(STORED, 2): (4, 7)}) == "Exam: reflexes normal. (Exhibit 4 - p. 7)"


def test_the_prose_writers_typed_name_is_written_as_the_records_store_it() -> None:
    from packs.law_ca.chronology import cite_files

    assert cite_files.canonical(f"Seen. (FILE: {TYPED.upper()}, p. 1)", {STORED}) == f"Seen. (FILE: {STORED}, p. 1)"


def test_a_name_two_stored_files_share_under_the_key_is_dropped_with_that_reason() -> None:
    from packs.law_ca.chronology import cite_files

    planned = {"inventory": [{"file": "Mesa Neuro  1.pdf"}, {"file": "MESA NEURO 1.pdf"}], "duplicates": []}
    rows = [{"entries": ["v1"], "cites": []}]
    entries = [{"id": "v1", "cites": []}]
    _k, _f, alias, dropped = cite_files.hold_to_records(
        rows, entries, {"v1": "x (FILE: mesa neuro 1.pdf, p. 1)"}, planned
    )
    assert alias == {} and [d["why"] for d in dropped] == ["cites_name_of_two_files"]


def test_a_form_title_file_joins_the_printed_sibling_and_the_provider_is_one_exhibit_of_three() -> None:
    # 299009: code's first pass had "Redwood Cooperative" (2 files) and a release form's title holding the client's
    # name (1 file). The agent proposed "RC Elmdale ED" for the 2 and "Redwood" for the form; both were refused,
    # giving 2 exhibits where the hand set has 1 of 3 files.
    form = "Authorization to Release Records - Dana Whitcombe"
    first = {"RC1.pdf": "Redwood Cooperative", "RC2.pdf": "Redwood Cooperative", "ROI.pdf": form}
    pages = {"RC1.pdf": "Redwood Cooperative Elmdale emergency department. Visit note.",
             "RC2.pdf": "Redwood Cooperative follow-up. Visit note.",
             "ROI.pdf": "Redwood. Authorization to release records of Dana Whitcombe."}  # fmt: skip
    unsafe = set(PG.unsafe_names(sorted(set(first.values())), ["Dana Whitcombe"]))
    assert unsafe == {form}
    proposed = {"groups": [{"name": "RC Elmdale ED", "files": [{"file": "RC1.pdf"}, {"file": "RC2.pdf"}]},
                           {"name": "Redwood", "files": [{"file": "ROI.pdf"}]}]}  # fmt: skip
    got, verdicts = PG.checked(proposed, first, lambda f, p: pages[f], pages.get, unsafe)
    assert got["RC1.pdf"] == got["RC2.pdf"] == "Redwood Cooperative"  # the retitle with no evidence of its own
    assert got["ROI.pdf"] == "Redwood"  # rule (a): the form's title failed its own check
    got = PG.settled_names(got, first, pages.get)
    got, merged = PG.merge_unsafe(got, first, unsafe, pages.get)
    assert got == {"RC1.pdf": "Redwood Cooperative", "RC2.pdf": "Redwood Cooperative", "ROI.pdf": "Redwood Cooperative"}
    assert merged[0]["into"] == "Redwood Cooperative"
    assert PG.unsafe_names(sorted(set(got.values()) | {"RC Elmdale ED", "Redwood"}), ["Dana Whitcombe"]) == []


LMC = "LMC Hospital"
FIM = "Family & Internal Medicine - Copper Ridge"
# One matter's exhibit 1's shape: a hospital (1 file) and a clinic (2 files). Each file prints its own name; the
# system's name is printed on every page; the clinic's name also appears once on the hospital's record (a
# referral), so two names are printed on every member file and the page count decides.
LARKSPUR = {
    "LMC.pdf": ["LMC Hospital. LARKSPUR MEDICAL CENTER Emergency Department. Visit note.",
                "LARKSPUR MEDICAL CENTER. Discharge. Follow up at Family & Internal Medicine - Copper Ridge."],
    "FIM1.pdf": ["Family & Internal Medicine - Copper Ridge, Larkspur Medical Center. Office visit.",
                 "LARKSPUR MEDICAL CENTER. Plan."],
    "FIM2.pdf": ["Family & Internal Medicine - Copper Ridge. LARKSPUR MEDICAL CENTER. Office visit.",
                 "Larkspur Laboratory. LARKSPUR MEDICAL CENTER. Results."],
}  # fmt: skip
LARKSPUR_FIRST = {"LMC.pdf": LMC, "FIM1.pdf": FIM, "FIM2.pdf": FIM}
LARKSPUR_CANDIDATES = {"Larkspur Medical Center", LMC, "Larkspur Laboratory"}


def _pages(texts: dict[str, list[str]]) -> Any:
    return lambda f: texts.get(f, [])


def test_a_merged_exhibit_takes_the_name_printed_on_every_member_on_the_most_pages_whatever_the_agent_said() -> None:
    # Two names are on every member file (the clinic's and the system's); the system's is on all six pages, the
    # clinic's on four: the system's, in the casing the pages most often print it (four of six in capitals).
    count = {"LMC.pdf": 2, "FIM1.pdf": 30, "FIM2.pdf": 40}  # the clinic covers the most pages: not rule 1's measure
    runs = [
        PG.titles(
            dict.fromkeys(LARKSPUR_FIRST, agent), LARKSPUR_FIRST, set(), LARKSPUR_CANDIDATES, count, _pages(LARKSPUR)
        )  # fmt: skip
        for agent in ("LARKSPUR MEDICAL CENTER", LMC, FIM, "Larkspur Hospital", "Family Medicine")
    ]
    assert all(r == runs[0] for r in runs)  # every run the same, whatever the agent proposed
    assert set(runs[0].values()) == {"LARKSPUR MEDICAL CENTER"}


def test_a_merge_with_no_shared_printed_name_takes_the_member_covering_the_most_pages_then_by_name() -> None:
    texts = {
        "A.pdf": ["Valley Imaging. Report."],
        "B.pdf": ["Ridge Orthopedics. Visit."],
        "C.pdf": ["Ridge Orthopedics."],
    }
    first = {"A.pdf": "Valley Imaging", "B.pdf": "Ridge Orthopedics", "C.pdf": "Ridge Orthopedics"}
    for agent in ("Valley Imaging", "Ridge Ortho Group", "Imaging and Ortho"):
        got = PG.titles(
            dict.fromkeys(first, agent), first, set(), {}, {"A.pdf": 9, "B.pdf": 2, "C.pdf": 3}, _pages(texts)
        )
        assert set(got.values()) == {"Valley Imaging"}, agent
        tie = PG.titles(
            dict.fromkeys(first, agent), first, set(), {}, {"A.pdf": 5, "B.pdf": 2, "C.pdf": 3}, _pages(texts)
        )
        assert set(tie.values()) == {"Ridge Orthopedics"}, agent  # 5 pages each: by name


def test_the_agents_name_never_titles_even_with_an_address_beside_it() -> None:
    texts = {"A.pdf": ["AEMC. Arden Elmdale Medical Center, 1 Medical Plaza Dr, Elmdale CA 95999, "
                       "(916) 781-1000. Visit note for the patient."],
             "B.pdf": ["AEMC. Arden Elmdale Medical Center. Imaging report."]}  # fmt: skip
    first = {"A.pdf": "AEMC Imaging Dept", "B.pdf": "AEMC Imaging Dept"}
    texts = {f: [t.replace("AEMC.", "AEMC Imaging Dept.") for t in ts] for f, ts in texts.items()}
    for agent in ("Arden Elmdale Medical Center", "Arden Health"):
        got = PG.titles(dict.fromkeys(first, agent), first, set(), {}, {}, _pages(texts))
        assert set(got.values()) == {"AEMC Imaging Dept"}, agent


def test_an_unattributed_bundle_keeps_unattributed_records_never_a_refused_name() -> None:
    # 299008: four files code could not attribute, titled with a name refused as not printed on them.
    texts = {f: ["Imaging report. Impression: no acute finding."] for f in ("U1.pdf", "U2.pdf", "U3.pdf", "R.pdf")}
    first = dict.fromkeys(("U1.pdf", "U2.pdf", "U3.pdf"), EX.UNATTRIBUTED) | {"R.pdf": "Clearview MRI - Elmdale"}
    for agent in ("Clearview MRI - Elmdale", "Arden Health", EX.UNATTRIBUTED):
        got = PG.titles(dict.fromkeys(first, agent), first, set(), {}, {"R.pdf": 9}, _pages(texts))
        assert set(got.values()) == {EX.UNATTRIBUTED}, agent


def test_the_redwood_shape_gives_redwood_permanente_whatever_the_agent_proposes() -> None:
    form = "Authorization to Release Records - Dana Whitcombe"
    first = {"RC1.pdf": "Redwood Cooperative", "RC2.pdf": "Redwood Cooperative", "ROI.pdf": form}
    pages = {"RC1.pdf": "Redwood Cooperative Elmdale emergency department. Visit note.",
             "RC2.pdf": "Redwood Cooperative follow-up. Visit note.",
             "ROI.pdf": "Redwood. Authorization to release records of Dana Whitcombe."}  # fmt: skip
    unsafe = set(PG.unsafe_names(sorted(set(first.values())), ["Dana Whitcombe"]))
    proposals = [
        [{"name": "RC Elmdale ED", "files": ["RC1.pdf", "RC2.pdf"]}, {"name": "Redwood", "files": ["ROI.pdf"]}],
        [{"name": "Redwood Cooperative Elmdale", "files": ["RC1.pdf", "RC2.pdf", "ROI.pdf"]}],
        [{"name": "REDWOOD", "files": ["RC1.pdf", "RC2.pdf", "ROI.pdf"]}],
        [{"name": "Redwood Cooperative", "files": ["RC1.pdf", "RC2.pdf"]}],
    ]
    labels = {"ROI.pdf": {"Redwood"}}  # the labels step read the form's facility as printed
    runs = []
    for groups in proposals:
        proposed = {"groups": [{"name": g["name"], "files": [{"file": f} for f in g["files"]]} for g in groups]}
        got, _v = PG.checked(proposed, first, lambda f, p: pages[f], pages.get, unsafe)
        got = PG.settled_names(got, first, pages.get)
        got, _m = PG.merge_unsafe(got, first, unsafe, pages.get, labels)
        runs.append(PG.titles(got, first, unsafe, set(), {"RC1.pdf": 3, "RC2.pdf": 2, "ROI.pdf": 1},
                              lambda f: [pages[f]]))  # fmt: skip
    assert all(r == dict.fromkeys(first, "Redwood Cooperative") for r in runs), runs


def test_an_unattributed_bundle_takes_a_name_printed_on_every_file_though_no_visit_row_names_it() -> None:
    # Unseen variation: three files code could not attribute (no visit row or page label names a provider), a
    # counseling practice's name printed on each, on one only on its cover page. The name reaches code only as a
    # name the job saw (here, the agent's proposal); code titles with it because its own search finds it on every
    # file, on every page read.
    texts = {"C1.pdf": ["Lakeside Counseling Group. Session note.", "Session note, continued."],
             "C2.pdf": ["Intake. Lakeside Counseling Group, Suite 4."],
             "C3.pdf": ["Fax cover: Lakeside Counseling Group", "Progress note."]}  # fmt: skip
    first = dict.fromkeys(texts, EX.UNATTRIBUTED)
    runs = [
        PG.titles(
            dict.fromkeys(first, agent), first, set(), {"Lakeside Counseling Group", agent}, {}, _pages(texts)
        )  # fmt: skip
        for agent in ("Lakeside Counseling", "Unattributed Records", "Dr. Lee")
    ]
    assert all(set(r.values()) == {"Lakeside Counseling Group"} for r in runs), runs
    # Printed on two of the three files: not the bundle's name.
    texts["C2.pdf"] = ["Intake. Suite 4."]
    got = PG.titles(first, first, set(), {"Lakeside Counseling Group"}, {}, _pages(texts))
    assert set(got.values()) == {EX.UNATTRIBUTED}


def test_a_code_name_refused_as_not_printed_on_its_care_pages_titles_nothing_though_a_cover_prints_it() -> None:
    clinical = {"R.pdf": "Imaging report. Impression: no acute finding.", "U.pdf": "Imaging report."}
    every = {"R.pdf": ["Fax header: Clearview MRI - Elmdale", clinical["R.pdf"]],
             "U.pdf": ["Fax header: Clearview MRI - Elmdale", clinical["U.pdf"]]}  # fmt: skip
    first = {"R.pdf": "Clearview MRI - Elmdale", "U.pdf": EX.UNATTRIBUTED}
    got = PG.titles(dict.fromkeys(first, "X"), first, set(), {"Clearview MRI - Elmdale"}, {}, _pages(every),
                    clinical.__getitem__)  # fmt: skip
    assert set(got.values()) == {EX.UNATTRIBUTED}
