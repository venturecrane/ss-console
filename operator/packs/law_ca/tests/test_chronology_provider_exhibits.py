"""The chronology's exhibits in the firm's standard, and the hold before filing when they are missing.

2026-12-10: a partner wrote that a chronology came with no exhibits; SMD filed them by hand. The workspace's
exhibits step made one exhibit per FILE, holding only the cited pages and named by the file, and on that job
filed none. The firm's standard, delivered through 2026-12-07 by the old route (``tasks/stages/exhibits.py``):
one exhibit per provider, its whole records in date order, numbered by each provider's first date, titled
``Exhibit N - <Provider> - MM-DD-YYYY - MM-DD-YYYY (<Record Type>).pdf``, cited ``(Exhibit N - p. X)`` with X
the page within the exhibit, and an Exhibit List. Invented records only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import compose_content as CN, exhibits, filing
from packs.law_ca.chronology import provider_groups as PG
from packs.law_ca.tests import chron_support as s
from document_deliverables.runs.api import Done, NeedHelp

#: Two providers, cited out of date order: the later PT visit's row comes first.
ENTRIES = [
    {"id": "pt1", "provider": "Mesa PT", "date": "2025-05-02"},
    {"id": "or1", "provider": "Desert Ortho", "date": "2025-03-04"},
    {"id": "or2", "provider": "Desert Ortho", "date": "2025-04-16"},
    {"id": "un1", "provider": "", "date": "2025-07-01"},
]
ROWS = [
    {"entries": ["pt1"], "date": "2025-05-02", "cites": [{"file": "PT Notes.pdf", "page": 2}]},
    {"entries": ["or2"], "date": "2025-04-16", "cites": [{"file": "Ortho Bill.pdf", "page": 1}]},
    {"entries": ["or1"], "date": "2025-03-04", "cites": [{"file": "Ortho Notes.pdf", "page": 3}]},
    {"entries": ["un1"], "date": "2025-07-01", "cites": [{"file": "Loose Page.pdf", "page": 1}]},
]
WHOLE = {"PT Notes.pdf": [1, 2, 3], "Ortho Notes.pdf": [1, 2, 3, 4], "Ortho Bill.pdf": [1, 2]}


class Ctx:
    """The Doorway's cut as a stand-in: the cut file lists the pages it holds."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.kept, self.asked = tmp, {}, []
        (tmp / "scratch").mkdir()

    def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
        assert target == "cut_pages"
        self.asked.append(query)
        out = self.tmp / f"cut-{len(self.asked)}.pdf"
        out.write_text(repr(query.get("pieces") or [query]))
        return {"path": str(out)}

    def scratch(self) -> str:
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        self.kept[name] = (self.tmp / "scratch" / file).read_bytes()
        return {"name": name, "sha256": "0" * 64, "size": len(self.kept[name])}


def _made(tmp: Path, start: int = 1) -> list[dict[str, Any]]:
    return exhibits.make(Ctx(tmp), "M-1", ROWS, ENTRIES, WHOLE, start)["exhibits"]


def test_one_exhibit_per_provider_numbered_by_its_first_date_and_titled_as_the_firm_titles_them(
    tmp_path: Path,
) -> None:
    assert [x["name"] for x in _made(tmp_path)] == [
        "Exhibit 1 - Desert Ortho - 03-04-2025 - 04-16-2025 (Medical Records & Bills).pdf",
        "Exhibit 2 - Mesa PT - 05-02-2025 (Medical Records).pdf",
        "Exhibit 3 - Unattributed Records - 07-01-2025 (Medical Records).pdf",
    ]


def test_an_exhibit_holds_the_providers_whole_records_in_date_order_cut_as_one_pdf(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    ortho = exhibits.make(ctx, "M-1", ROWS, ENTRIES, WHOLE, 1)["exhibits"][0]
    assert ortho["files"] == ["Ortho Notes.pdf", "Ortho Bill.pdf"]  # the notes' visit (03-04) before the bill's
    assert ortho["pages"] == [
        *(["Ortho Notes.pdf", p] for p in (1, 2, 3, 4)),
        ["Ortho Bill.pdf", 1],
        ["Ortho Bill.pdf", 2],
    ]
    assert ctx.asked[0] == {
        "matter": "M-1",
        "pieces": [{"file": "Ortho Notes.pdf", "pages": [1, 2, 3, 4]}, {"file": "Ortho Bill.pdf", "pages": [1, 2]}],
    }


def test_a_citation_is_the_page_within_the_exhibit_and_the_list_names_each_exhibit(tmp_path: Path) -> None:
    made = _made(tmp_path)
    pages_of = CN.exhibit_pages(made)
    from packs.law_ca.chronology import entry_parts as EP

    def cites(text: str) -> str:
        return CN.exhibit_cites(EP.Para(EP.segments(text)), pages_of)

    assert cites("Bill. (FILE: Ortho Bill.pdf, p. 1)") == "Bill. (Exhibit 1 - p. 5)"
    assert cites("PT. (FILE: PT Notes.pdf, p. 2)") == "PT. (Exhibit 2 - p. 2)"
    assert CN.exhibit_rows(made) == [
        ["1", "Desert Ortho - 03-04-2025 - 04-16-2025 (Medical Records & Bills)"],
        ["2", "Mesa PT - 05-02-2025 (Medical Records)"],
        ["3", "Unattributed Records - 07-01-2025 (Medical Records)"],
    ]


def test_an_update_numbers_on_from_the_delivered_exhibits(tmp_path: Path) -> None:
    assert [x["number"] for x in _made(tmp_path, start=8)] == [8, 9, 10]


def test_a_file_cited_by_two_providers_goes_with_the_one_most_of_its_visits_name(tmp_path: Path) -> None:
    # One vote per visit, as the old route's index row is one per visit (records_contract.providers.lane_name).
    entries = [*ENTRIES, {"id": "pt2", "provider": "Mesa PT", "date": "2025-05-09"}]
    rows = [*ROWS, {"entries": ["pt1"], "date": "2025-05-02", "cites": [{"file": "Ortho Bill.pdf", "page": 2}]},
            {"entries": ["pt2"], "date": "2025-05-09", "cites": [{"file": "Ortho Bill.pdf", "page": 1}]}]  # fmt: skip
    made = exhibits.make(Ctx(tmp_path), "M-1", rows, entries, WHOLE, 1)["exhibits"]
    # by first date: the bill is cited on 04-16
    assert {x["provider"]: x["files"] for x in made}["Mesa PT"] == ["Ortho Bill.pdf", "PT Notes.pdf"]


# -- the hold before filing ------------------------------------------------------------------------------


GOOD = "Visit. (Exhibit 1 - p. 1-6) (Exhibit 2 - p. 3) (Exhibit 3 - p. 1)"


def _listed(made: list[dict[str, Any]]) -> list[tuple[int, str]]:
    return [(int(n), d) for n, d in CN.exhibit_rows(made)]


def test_missing_exhibits_hold_and_every_landing_citation_passes(tmp_path: Path) -> None:
    made = _made(tmp_path)
    listed = _listed(made)
    assert exhibits.missing(GOOD, listed, made, set(), rows=4) == []
    assert exhibits.missing(GOOD, listed, [], set(), rows=4) == ["no exhibit was made for the 4 rows of the chronology"]
    assert exhibits.missing(GOOD + " (Exhibit 4 - p. 1)", listed, made, set(), rows=4) == [
        "(Exhibit 4 - p. 1) cites an exhibit that was not made"
    ]
    assert exhibits.missing(GOOD + " (Exhibit 2 - p. 2-4)", listed, made, set(), rows=4) == [
        "(Exhibit 2 - p. 2-4) cites a page Exhibit 2 does not hold (it holds 3; p. 4)"
    ]
    old = GOOD + " Old visit. (Exhibit 9 - p. 40) (Exhibit 9, p. 41)"  # the firm's own delivered rows, as written
    assert exhibits.missing(old, [*listed, (9, "Old Clinic")], made, {9}, rows=4) == []


def test_a_listed_and_cited_exhibit_never_filed_is_held(tmp_path: Path) -> None:
    # 2026-12-10: two chronologies cited and listed exhibits, and none was ever filed.
    made = _made(tmp_path)
    assert "no exhibit was made" in exhibits.missing(GOOD, _listed(made), [], set(), rows=4)[0]


def test_a_title_without_its_date_span_as_the_firm_writes_it_is_held(tmp_path: Path) -> None:
    # (a) a title came out with no date. The rule: one date for a provider seen on one day, two otherwise.
    made = _made(tmp_path)
    assert [x["name"].split(" - ", 2)[2] for x in made][1:] == ["05-02-2025 (Medical Records).pdf",
                                                              "07-01-2025 (Medical Records).pdf"]  # fmt: skip

    def held(name: str) -> list[str]:
        bad = [*made[:1], {**made[1], "name": name, "title": name.removesuffix(".pdf")}, *made[2:]]
        return exhibits.missing(GOOD, _listed(bad), bad, set(), rows=4)

    assert held("Exhibit 2 - Mesa PT -  (Medical Records).pdf") == [
        "Exhibit 2 - Mesa PT -  (Medical Records).pdf does not carry its date span"
    ]
    twice = "Exhibit 2 - Mesa PT - 05-02-2025 - 05-02-2025 (Medical Records).pdf"  # one day, written as a span
    assert held(twice) == [f"{twice} does not carry its date span"]
    wrong = "Exhibit 2 - Mesa PT - 05-03-2025 (Medical Records).pdf"  # not the provider's own date
    assert held(wrong) == [f"{wrong} does not carry its date span"]


def test_a_citation_not_written_with_its_hyphen_is_held(tmp_path: Path) -> None:
    # (b) two short forms cited "(Exhibit N, p. X)".
    made = _made(tmp_path)
    got = exhibits.missing(GOOD.replace("(Exhibit 2 - p. 3)", "(Exhibit 2, p. 3)"), _listed(made), made, set(), rows=4)
    assert got == ["(Exhibit 2, p. 3) is not written (Exhibit 2 - p. X)"]


def test_an_exhibit_list_that_differs_from_the_filed_titles_is_held(tmp_path: Path) -> None:
    # (c) one list differed from the filed titles in 4 rows.
    made = _made(tmp_path)
    listed = [(n, d.replace(" (Medical Records)", "")) if n == 2 else (n, d) for n, d in _listed(made)]
    got = exhibits.missing(GOOD, listed, made, set(), rows=4)
    assert got == [
        "Exhibit List row 2 is 'Mesa PT - 05-02-2025', the filed exhibit is 'Mesa PT - 05-02-2025 (Medical Records)'"
    ]
    assert "Exhibit List row 3 is None" in exhibits.missing(GOOD, _listed(made)[:2], made, set(), rows=4)[0]


def test_an_exhibit_list_row_never_cited_is_held(tmp_path: Path) -> None:
    # (d) the Exhibit List carries no row that is never cited.
    made = _made(tmp_path)
    got = exhibits.missing(GOOD.replace(" (Exhibit 3 - p. 1)", ""), _listed(made), made, set(), rows=4)
    assert got == ["Exhibit List names Exhibit 3, which the chronology never cites"]


def test_a_provider_none_of_whose_cited_pages_could_be_cut_takes_no_number_and_no_list_row(tmp_path: Path) -> None:
    # (d), by construction: the PT notes' cited page 2 is refused; pages 1 and 3 alone would be an exhibit
    # no citation names.
    class Refusing(Ctx):
        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            if query.get("file") == "PT Notes.pdf" and 2 in query["pages"]:
                raise RuntimeError("ValueError: cut_oversize: came out past its pages")
            return super().read(target, query)

    got = exhibits.make(Refusing(tmp_path), "M-1", ROWS, ENTRIES, WHOLE, 1)
    assert [x["provider"] for x in got["exhibits"]] == ["Desert Ortho", "Unattributed Records"]
    assert [x["number"] for x in got["exhibits"]] == [1, 2]
    assert {"file": "PT Notes.pdf", "page": 2, "reason": "too_large"} in got["too_large"]
    assert [r[0] for r in CN.exhibit_rows(got["exhibits"])] == ["1", "2"]


def _composed(tmp_path: Path) -> s.Ctx:
    ctx = s.Ctx(tmp_path)
    step, outcome = s.run(ctx, until="compose")
    assert step == "compose" and isinstance(outcome, Done), outcome
    return ctx


def test_a_chronology_with_no_exhibits_is_held_before_anything_is_filed(tmp_path: Path) -> None:
    ctx = _composed(tmp_path)
    ctx.results["exhibits"] = {"exhibits": [], "too_large": []}  # the 2026-12-10 job: nothing cut, nothing filed
    step, outcome = s.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == filing.EXHIBITS_MISSING
    assert "no exhibit was made" in outcome.tried and ctx.effects == []


def test_a_citation_past_its_exhibits_pages_is_held_before_anything_is_filed(tmp_path: Path) -> None:
    ctx = _composed(tmp_path)
    first = ctx.results["exhibits"]["exhibits"][0]
    first["pages"] = first["pages"][:1]  # the exhibit filed holds one page; the chronology cites more of it
    step, outcome = s.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == filing.EXHIBITS_MISSING
    assert "does not hold (it holds 1;" in outcome.tried and ctx.effects == []


def test_the_whole_kind_files_one_exhibit_per_provider_and_every_citation_lands(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    assert s.run(ctx)[0] == "file"
    names = [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")]
    assert names == [
        "Exhibit 1 - Saguaro Valley Orthopedics - 03-04-2025 - 04-16-2025 (Medical Records).pdf",
        "Exhibit 2 - Palo Verde Physical Therapy - 03-18-2025 - 05-06-2025 (Medical Records).pdf",
    ]
    doc = s.filed(ctx, "Medical Chronology - Dana Whitcombe.docx")
    from packs.law_ca.chronology import compose_check as CC, table

    assert [n for n, _ in CC.listed_exhibits(doc)] == [1, 2]
    made = ctx.results["exhibits"]["exhibits"]
    assert exhibits.missing(table.text_of(table.read_xml(doc)), CC.listed_exhibits(doc), made, set(), rows=1) == []


# -- grouping by the old route's rules, and dates that are never empty (seat rehearsal of one matter, 2026-12-10) ----
#
# The rehearsal made 12 exhibits where the firm's standard gives 7: one system under two names, one provider
# under spelling, location and capitals variants, and 84 pages of known providers under Unattributed Records.
# One title came out with no date. Invented providers only.


def _entry(i: str, provider: str, date: str, file: str) -> dict[str, Any]:
    return {"id": i, "provider": provider, "date": date, "cites": [{"file": file, "page": 1}]}


VARIANTS = [
    _entry("a", "DESERT ORTHO", "2025-03-04", "Ortho 1.pdf"),
    _entry("b", "Desert Ortho - Mesa", "2025-03-10", "Ortho 2.pdf"),  # a location suffix
    _entry("c", "Desert Ortho, Jane Roe, MD", "2025-03-20", "Ortho 3.pdf"),  # a clinician
    _entry("d", "Banner Health", "2025-02-01", "ED.pdf"),
    _entry("e", "Banner Desert Imaging Center", "2025-02-02", "CT.pdf"),  # a sub-brand of the system
    _entry("f", "MESA PT", "2025-04-01", "PT 1.pdf"),
    _entry("g", "Mesa Pt", "2025-04-08", "PT 2.pdf"),  # capitals
    _entry("h", "Kierland Family Practice", "2025-05-01", "FP 1.pdf"),
    _entry("i", "Kierlnad Family Practice", "2025-05-09", "FP 2.pdf"),  # two letters swapped
    _entry("j", "", "2025-04-15", "Mesa PT notes.pdf"),  # no visit names it: its file name does
    _entry("k", "Desert Spine Center", "2025-06-01", "Spine.pdf"),  # alike, nothing printed in common
    _entry("m", "Mesa Pain Clinic", "2025-06-02", "Pain 1.pdf"),
    _entry("n", "Meza Pain Clinic", "2025-06-03", "Pain 2.pdf"),  # spelled alike, other phone and doctor
]
#: What each file's pages print. No alias table: every merge rests on this.
PRINTED = {
    "Ortho 1.pdf": "Desert Ortho. 4410 N Scottsdale Road. (480) 555-0101.",
    "Ortho 2.pdf": "Desert Ortho, Mesa office. 120 E Main Street. (480) 555-0177.",
    "Ortho 3.pdf": "Desert Ortho visit note.",
    "ED.pdf": "Banner Health emergency department. Questions: (602) 555-0100.",
    "CT.pdf": "Banner Desert Imaging Center. Billing (602) 555-0100.",
    "FP 1.pdf": "Seen by Jane Smith, MD for neck pain.",
    "FP 2.pdf": "Follow-up with Dr. Jane Smith.",
    "Spine.pdf": "Desert Spine Center. (480) 555-0999.",
    "Pain 1.pdf": "Mesa Pain Clinic, (480) 555-0300, Ann Lee, MD.",
    "Pain 2.pdf": "Meza Pain Clinic, (602) 555-0400, Bob Park, DO.",
}


def test_name_variants_merge_on_page_evidence_alone_and_alike_names_without_it_stay_apart(tmp_path: Path) -> None:
    first, merged = PG.code_providers(_rows_of(VARIANTS), VARIANTS, None, lambda f: PRINTED.get(f, ""))
    got = {**exhibits.make(Ctx(tmp_path), "M-1", _rows_of(VARIANTS), VARIANTS, {}, 1, first), "provider_merges": merged}
    assert {x["provider"]: x["files"] for x in got["exhibits"]} == {
        "Banner Health": ["ED.pdf", "CT.pdf"],
        "Desert Ortho": ["Ortho 1.pdf", "Ortho 2.pdf", "Ortho 3.pdf"],
        "Mesa Pt": ["PT 1.pdf", "PT 2.pdf", "Mesa PT notes.pdf"],
        "Kierland Family Practice": ["FP 1.pdf", "FP 2.pdf"],
        "Desert Spine Center": ["Spine.pdf"],
        "Mesa Pain Clinic": ["Pain 1.pdf"],
        "Meza Pain Clinic": ["Pain 2.pdf"],
    }
    rules = {(m["into"], m["rule"]) for m in got["provider_merges"]}
    assert ("Banner Health", "same_evidence") in rules and ("Kierland Family Practice", "same_evidence") in rules
    assert ("Desert Ortho", "same_name") in rules
    banner = next(m for m in got["provider_merges"] if m["into"] == "Banner Health")
    assert banner["evidence"] == "phone:6025550100"


def test_a_location_variant_whose_name_no_page_prints_stays_apart(tmp_path: Path) -> None:
    printed = {**PRINTED, "Ortho 2.pdf": "Mesa office. 120 E Main Street."}  # its pages never say Desert Ortho
    first, _merged = PG.code_providers(_rows_of(VARIANTS), VARIANTS, None, lambda f: printed.get(f, ""))
    got = exhibits.make(Ctx(tmp_path), "M-1", _rows_of(VARIANTS), VARIANTS, {}, 1, first)
    assert "Desert Ortho - Mesa" in {x["provider"] for x in got["exhibits"]}


def _rows_of(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"entries": [e["id"]], "date": e["date"], "cites": e["cites"]} for e in entries]


def test_an_exhibit_whose_rows_carry_no_date_is_dated_from_its_pages_then_its_provider(tmp_path: Path) -> None:
    entries = [
        {"id": "x1", "provider": "Clinic X", "date": None, "cites": [{"file": "X Notes.pdf", "page": 1}]},
        {"id": "x2", "provider": "Clinic X", "date": "2025-02-01", "cites": [{"file": "X Old.pdf", "page": 1}]},
        {"id": "y1", "provider": "Clinic Y", "date": None, "cites": [{"file": "Y Notes.pdf", "page": 1}]},
    ]
    rows = [{"entries": ["x1"], "date": None, "cites": entries[0]["cites"]},
            {"entries": ["y1"], "date": None, "cites": entries[2]["cites"]}]  # fmt: skip
    billing = [{"file": "Y Notes.pdf", "page": 1, "date": "2025-03-03", "amount_cents": 100}]
    made = exhibits.make(Ctx(tmp_path), "M-1", rows, entries, {}, 1, None, billing)["exhibits"]
    assert [x["name"] for x in made] == [
        "Exhibit 1 - Clinic X - 02-01-2025 (Medical Records).pdf",  # the provider's other visit
        "Exhibit 2 - Clinic Y - 03-03-2025 (Medical Records).pdf",  # a billed line on its own pages
    ]
    assert all(exhibits.EX.dated(x["name"], x["dates"]) for x in made)


def test_initials_and_the_name_spelled_out_merge_on_printed_evidence_and_alike_initials_without_it_stay_apart() -> None:
    from packs.law_ca.chronology import provider_merge as PM

    names = ["ANC - Mesa", "Arizona Neurology Center", "ABC Imaging", "Arizona Back Center"]
    files = {n: [f"{n}.pdf"] for n in names}
    printed = {
        "ANC - Mesa.pdf": "ANC Mesa clinic. 2200 W Main Street. Follow-up.",
        "Arizona Neurology Center.pdf": "Arizona Neurology Center, 2200 W Main Street.",
        "ABC Imaging.pdf": "ABC Imaging. 9 E First Avenue. (480) 555-0111.",
        "Arizona Back Center.pdf": "Arizona Back Center. 70 N Center Street. (602) 555-0999.",
    }
    into, merged = PM.merges(names, files, printed.get)
    assert into["ANC - Mesa"] == into["Arizona Neurology Center"]
    assert into["ABC Imaging"] == "ABC Imaging" and into["Arizona Back Center"] == "Arizona Back Center"
    spelled = {**printed, "ANC - Mesa.pdf": "ANC Mesa: a location of Arizona Neurology Center. Follow-up."}
    into, _m = PM.merges(names, files, spelled.get)  # the full name printed on the initials' own pages
    assert into["ANC - Mesa"] == into["Arizona Neurology Center"]


def _docx(body: str) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body>{body}</w:body></w:document>")
    return buffer.getvalue()


class _Grouped:
    def __init__(self, flagged: list[str]) -> None:
        self.flagged = flagged

    def result_of(self, step: str) -> dict[str, object]:
        assert step == "group"
        return {"flagged": self.flagged}


def test_a_flagged_name_planted_in_the_prose_is_found_before_anything_is_filed() -> None:
    from packs.law_ca.chronology import filing

    form = "Authorization to Release Records - Dana Whitcombe"
    # The form's title split across two runs of one paragraph of prose, as Word writes it, with an entity.
    prose = ("<w:p><w:r><w:t>Seen for follow-up; see Authorization to Release </w:t></w:r>"
             "<w:r><w:t>Records - Dana  Whitcombe (Exhibit 1 - p. 3).</w:t></w:r></w:p>")  # fmt: skip
    clean = "<w:p><w:r><w:t>Seen for follow-up at Redwood Cooperative (Exhibit 1 - p. 3).</w:t></w:r></w:p>"
    ctx: Any = _Grouped([form])
    none: Any = _Grouped([])
    titles = ["Exhibit 1 - Redwood Cooperative - 01-02-2025 - 03-04-2025 (Medical Records).pdf"]
    assert filing.unsafe_in(ctx, [_docx(prose)], titles) == 1
    assert filing.unsafe_in(ctx, [_docx(clean)], titles) == 0
    assert (
        filing.unsafe_in(ctx, [_docx(clean), _docx(f"<w:p><w:r><w:t>{form}</w:t></w:r></w:p>")], titles) == 1
    )  # the review notes
    assert filing.unsafe_in(ctx, [_docx(clean)], [f"Exhibit 2 - {form} - 01-02-2025 (Medical Records).pdf"]) == 1
    assert filing.unsafe_in(none, [_docx(prose)], titles) == 0  # the client's name alone is a chronology's subject
