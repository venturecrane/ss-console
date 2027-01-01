"""Form interrogatories sent out by the Operator (2026-12-13): the firm's own
served sets decide the boxes, the caption and the set number, by code.

Every set here is synthetic: the firm-style blank (``forms_firm_blank``) filled
with invented names, or the court's own Rev. 2008 copy with boxes checked.
Nothing comes from a firm's file."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

import forms_tool
from forms_firm_blank import ATTORNEY, court_2008_served, firm_served, firm_style_blank
from tasks.drafting.forms import (
    caption,
    catalog,
    disc001,
    firm_blank,
    form_gate,
    pattern,
    propound,
    revision_map,
    set_count,
)
from tasks.drafting.forms import form_fill as pf
from tasks.drafting.forms.stocked import Hold, SetRead, Stocked

PERSON = ("1.1", "2.1", "2.2", "4.1", "12.1", "16.1", "20.1", "4(a)(1)")
COMPANY = ("1.1", "3.1", "4.1", "12.1", "16.1", "20.1", "4(a)(1)")
MV = "motor_vehicle"


def _stock(pdf: bytes, kind: str | None, *, case_class: str = MV, revision: str = "2024-01-01") -> Stocked:
    return Stocked(pdf, revision, case_class, kind)


@pytest.fixture(scope="module")
def blank() -> bytes:
    return firm_style_blank()


@pytest.fixture(scope="module")
def stocked(blank: bytes) -> list[Stocked]:
    """Three person sets and three company sets, each from another invented matter."""
    out = [
        _stock(firm_served(PERSON, case_number=f"XX-10{i}", answering=f"PAT DRIVER{i}", blank=blank), "person")
        for i in range(3)
    ]
    out += [
        _stock(firm_served(COMPANY, case_number=f"XX-20{i}", answering=f"ACME {i} INC", blank=blank), "company")
        for i in range(3)
    ]
    return out


def _inputs(attorney: str = "Robin Q Sample", **kw: object) -> caption.CaptionInputs:
    base: dict[str, object] = dict(
        attorney=attorney,
        county=caption.Checked("EXAMPLE", True),
        case_number=caption.Checked("XX-9999", True),
        clients=("ALEX CLIENT",),
        plaintiff="ALEX CLIENT",
        first_defendant="SAM DRIVER",
        et_al=False,
    )
    base.update(kw)
    return caption.CaptionInputs(**base)  # type: ignore[arg-type]


# -- the box pattern: majority over a floor ------------------------------------------


def _reads(*sets: tuple[tuple[str, ...], str | None]) -> list[SetRead]:
    cat = catalog.load()
    return [SetRead(Stocked(b"", "2024-01-01", MV, kind), cat, frozenset(on)) for on, kind in sets]


def test_a_box_is_on_with_a_strict_majority_of_at_least_three_sets() -> None:
    cur = catalog.load()
    got = pattern.decide(_reads((PERSON, "person"), (PERSON, "person"), (PERSON[:-2] + ("4(a)(1)",), "person")), cur)
    assert isinstance(got, pattern.Pattern)
    assert got.boxes == PERSON  # 20.1 checked by two of three: on
    assert "17.1" not in got.boxes  # off in every set: no rule of ours turns it on


def test_a_kind_of_case_not_known_holds_and_never_widens(stocked: list[Stocked]) -> None:
    """Every stocked set is motor vehicle; a task whose kind of case is not known
    or not checked holds rather than taking them as its pattern."""
    assert pattern.choose(stocked, None, "person") == Hold(pattern.UNSETTLED)
    (h,) = propound.fill_sets(
        [propound.PlanLine("SAM DRIVER", "person")], stocked, propound.MatterInputs(None, _inputs(), ())
    )
    assert h == Hold(pattern.UNSETTLED)


def test_fewer_than_three_sets_hold_naming_no_box() -> None:
    assert pattern.choose([], MV, "person") == Hold(pattern.UNSETTLED)


def test_a_tie_on_a_box_holds_naming_that_box() -> None:
    four = _reads(
        (PERSON, None), (PERSON, None), (PERSON[:-2] + ("4(a)(1)",), None), (PERSON[:-2] + ("4(a)(1)",), None)
    )
    got = pattern.decide(four, catalog.load())
    assert got == Hold(pattern.UNSETTLED, boxes=("20.1",))


def test_a_majority_for_the_firms_own_definition_holds() -> None:
    own = tuple(b for b in PERSON if b != "4(a)(1)") + ("4(a)(2)",)
    got = pattern.decide(_reads((own, None), (own, None), (own, None)), catalog.load())
    assert got == Hold(pattern.CUSTOM_DEFINITION, boxes=("4(a)(2)",))


def test_person_and_company_narrow_only_with_three_sets_of_that_kind(stocked: list[Stocked]) -> None:
    person = pattern.choose(stocked, MV, "person")
    company = pattern.choose(stocked, MV, "company")
    assert isinstance(person, pattern.Pattern) and person.boxes == PERSON
    assert isinstance(company, pattern.Pattern) and company.boxes == COMPANY
    # Not known: the wider group decides every box but those about one kind of
    # party (sections 2.0 and 3.0, by their printed titles), which hold.
    by_kind = tuple(n for n in catalog.load().numbers if n.split(".")[0] in ("2", "3"))
    assert pattern.choose(stocked, MV, None) == Hold(pattern.UNSETTLED, boxes=by_kind)
    # A person, with two person sets and three company sets stocked: the wider
    # group would ask the person a company's questions (3.1 on); only the two
    # person sets speak on 2.x and 3.x, below the floor, so it holds instead.
    assert pattern.choose(stocked[1:], MV, "person") == Hold(pattern.UNSETTLED, boxes=by_kind)
    # Another kind of case has no sets: hold.
    assert pattern.choose(stocked, "other", "person") == Hold(pattern.UNSETTLED)


# -- Rev. 2008 counts only through matching printed text -----------------------------


def test_the_2008_map_carries_only_numbers_whose_printed_text_matches() -> None:
    old, new = catalog.load_any(revision=catalog.REV_2008), catalog.load()
    m = revision_map.number_map(old, new)
    for k, v in m.items():
        if k in old.definition_boxes:
            continue
        assert old.get(k).text == new.get(v).text
    left_out = [n for n in old.numbers if n not in m]
    assert left_out and all(old.get(n).text != new.get(n).text for n in left_out)
    assert "2.3" in left_out  # a comma added in 2024 is enough to leave it out
    assert "1.1" in m and m["1.1"] == "1.1"
    # The printed INCIDENT definition changed, so a 2008 set has no say on 4(a)(1).
    assert "4(a)(1)" not in m


def test_a_2008_set_votes_only_on_the_boxes_the_map_carries(stocked: list[Stocked]) -> None:
    m = revision_map.number_map(catalog.load_any(revision=catalog.REV_2008), catalog.load())
    assert "20.1" in m and "2.3" not in m  # the premise: 20.1 printed the same, 2.3 not
    person = [s for s in stocked if s.answering_kind == "person"]
    old = court_2008_served(tuple(b for b in PERSON if b not in ("20.1", "4(a)(1)")) + ("2.3",))
    pool = person + [_stock(old, "person", revision="2008-01-01")] * 3
    got = pattern.choose(pool, MV, "person")
    # 20.1: three 2024 sets on, three 2008 sets off: the 2008 sets voted, and it is a tie.
    # 2.3: checked on every 2008 set, but its text changed, so only the 2024 sets (off) speak.
    # 4(a)(1): its printed definition changed, so only the 2024 sets (on) speak.
    assert got == Hold(pattern.UNSETTLED, boxes=("20.1",))


# -- a FILLED firm copy is read through the layout derived from it --------------------


def _filled_with_label_value(blank: bytes) -> bytes:
    """A filled copy whose city line holds text that is also a printed label."""
    cat = catalog.load()
    d = firm_blank.derive(blank, cat)
    vals = {
        **ATTORNEY,
        "city": "STATE:",
        "asking_party": "ALEX CLIENT",
        "answering_party": "SAM DRIVER",
        "set_number": "ONE",
    }
    return pf.fill(d.blank, disc001.spec(cat).with_blank(d.layout), vals, PERSON)


def _filled_with_typed_note(blank: bytes) -> bytes:
    """A filled copy with a note typed on its page (a viewer's add-text tool)."""
    doc = pymupdf.open(stream=firm_served(PERSON, blank=blank), filetype="pdf")
    doc[0].add_freetext_annot(pymupdf.Rect(400, 30, 560, 44), "Served by mail")
    return bytes(doc.tobytes())


@pytest.mark.parametrize("make", [_filled_with_label_value, _filled_with_typed_note])
def test_a_filled_firm_copy_reads_its_boxes_and_caption(blank: bytes, make: object) -> None:
    copy = make(blank)  # type: ignore[operator]
    read = firm_blank.read_copy(copy, catalog.load())
    assert read.on == frozenset(PERSON)
    assert read.values["answering_party"] == "SAM DRIVER" and read.values["attorney_name"] == ATTORNEY["attorney_name"]


# -- the printed revision, from the form's own pages -----------------------------------


def _pages(texts: list[str]) -> bytes:
    doc = pymupdf.open()
    for t in texts:
        page = doc.new_page()
        for i, line in enumerate(t.split("\n")):
            page.insert_text((40, 60 + 14 * i), line, fontsize=9)
    return bytes(doc.tobytes())


def test_the_revision_reads_without_a_space_after_the_comma() -> None:
    form = [f"DISC-001\nPage {i} of 8\nDISC-001 [Rev. January 1,2008]" for i in range(1, 9)]
    assert firm_blank.revision(_pages(form)) == catalog.REV_2008


def test_a_footer_on_another_page_never_decides_the_revision() -> None:
    form = [f"DISC-001\nPage {i} of 8\nDISC-001 [Rev. January 1, 2008]" for i in range(1, 9)]
    pos = "PROOF OF SERVICE\nDISC-001 [Rev. January 1, 2007]"  # not a form page: no "Page n of 8"
    assert firm_blank.revision(_pages([*form, pos])) == catalog.REV_2008
    assert firm_blank.revision(_pages([pos])) is None


# -- the caption ------------------------------------------------------------------------


def test_the_attorney_block_comes_from_the_attorneys_own_copy(stocked: list[Stocked]) -> None:
    got = caption.caption(stocked, _inputs(), "SAM DRIVER", "TWO")
    assert isinstance(got, dict)
    assert {k: got[k] for k in caption.ATTORNEY_ROLES if ATTORNEY[k]} == {k: v for k, v in ATTORNEY.items() if v}
    assert got["short_title"] == "ALEX CLIENT v. SAM DRIVER" and got["asking_party"] == "ALEX CLIENT"
    assert "date" not in got and "signature_name" not in got
    assert caption.caption(stocked, _inputs(et_al=True), "SAM DRIVER", "TWO")["short_title"].endswith(", et al.")  # type: ignore[index]


def test_a_caption_holds_when_no_copy_prints_the_attorney(stocked: list[Stocked]) -> None:
    assert caption.caption(stocked, _inputs(attorney="Jordan Elsewhere"), "SAM DRIVER", "ONE") == Hold(
        caption.MISSING_ATTORNEY, roles=("attorney_name",)
    )


def test_an_unchecked_county_or_case_number_holds_never_blank(stocked: list[Stocked]) -> None:
    got = caption.caption(
        stocked, _inputs(county=caption.Checked("EXAMPLE", False), case_number=None), "SAM DRIVER", "ONE"
    )
    assert got == Hold(caption.UNVERIFIED, roles=("county", "case_number"))


# -- the set number -----------------------------------------------------------------------


def test_no_earlier_set_is_set_one_in_the_firms_style(stocked: list[Stocked]) -> None:
    got = set_count.count([], ("ALEX CLIENT",), "SAM DRIVER", stocked)
    assert got == set_count.SetNumber(1, "ONE", 0)


def test_an_earlier_set_to_this_party_makes_set_two(blank: bytes, stocked: list[Stocked]) -> None:
    ours = firm_served(PERSON, asking="ALEX CLIENT", answering="SAM DRIVER", set_number="ONE", blank=blank)
    other_party = firm_served(PERSON, asking="ALEX CLIENT", answering="LEE OTHER", set_number="ONE", blank=blank)
    theirs = firm_served(PERSON, asking="SAM DRIVER", answering="ALEX CLIENT", set_number="ONE", blank=blank)
    got = set_count.count([ours, other_party, theirs, b"not a pdf"], ("ALEX CLIENT",), "SAM DRIVER", stocked)
    assert got == set_count.SetNumber(2, "TWO", 1)
    # A 2008 set counts too, read through its own lines.
    old = court_2008_served(("1.1",), asking="ALEX CLIENT", answering="SAM DRIVER", set_number="One")
    assert set_count.count([old], ("ALEX CLIENT",), "SAM DRIVER", stocked) == set_count.SetNumber(2, "TWO", 1)


def test_an_unreadable_form_or_a_gap_holds(blank: bytes, stocked: list[Stocked]) -> None:
    flat = _pages([f"DISC-001\nPage {i} of 8\nDISC-001 [Rev. January 1, 2024]" for i in range(1, 9)])
    assert set_count.count([flat], ("ALEX CLIENT",), "SAM DRIVER", stocked) == Hold(set_count.UNSURE)
    three = firm_served(PERSON, asking="ALEX CLIENT", answering="SAM DRIVER", set_number="THREE", blank=blank)
    assert set_count.count([three], ("ALEX CLIENT",), "SAM DRIVER", stocked) == Hold(
        set_count.UNSURE, roles=("set_number",)
    )


@pytest.mark.parametrize(
    "asking,answered,clients,party,unclear",
    [
        ("Plaintiff MARIA G. LOPEZ", "SAM DRIVER", ("Maria Lopez",), "SAM DRIVER", ("asking_party",)),
        ("ALEX CLIENT", "Defendant SAM DRIVER", ("ALEX CLIENT",), "SAM A. DRIVER", ("answering_party",)),
        ("Plaintiff ALEX CLIENT", "Defendant SAM DRIVER", ("ALEX CLIENT",), "SAM DRIVR", ("answering_party",)),
    ],
)  # fmt: skip
def test_a_caption_line_near_but_not_exactly_a_party_holds(
    blank: bytes,
    stocked: list[Stocked],
    asking: str,
    answered: str,
    clients: tuple[str, ...],
    party: str,
    unclear: tuple[str, ...],
) -> None:
    near = firm_served(PERSON, asking=asking, answering=answered, set_number="ONE", blank=blank)
    assert set_count.earlier_set(near, clients, party) == Hold(set_count.UNSURE, roles=unclear)
    assert set_count.count([near], clients, party, stocked) == Hold(set_count.UNSURE, roles=unclear)


@pytest.mark.parametrize(
    "asking,answered,clients,party",
    [
        ("Plaintiff ALEX CLIENT", "Defendant SAM DRIVER", ("Alex Client",), "SAM DRIVER"),
        ("ALEX CLIENT", "Defendant SAM DRIVER", ("ALEX CLIENT",), "SAM DRIVER, an individual"),
        ("Plaintiffs and Cross-Defendants ALEX CLIENT", "Defendant/Cross-Complainant SAM DRIVER, et al.", ("ALEX CLIENT",), "SAM DRIVER"),
    ],
)  # fmt: skip
def test_the_captions_grammar_around_a_name_is_set_aside(
    blank: bytes, asking: str, answered: str, clients: tuple[str, ...], party: str
) -> None:
    earlier = firm_served(PERSON, asking=asking, answering=answered, set_number="ONE", blank=blank)
    assert set_count.earlier_set(earlier, clients, party) == 1
    assert set_count.bare_name("Plaintiff ALEX CLIENT'S") == "ALEX CLIENT"


def test_a_line_sharing_no_name_word_is_plainly_another_partys(blank: bytes) -> None:
    theirs = firm_served(PERSON, asking="Defendant SAM DRIVER", answering="Plaintiff ALEX CLIENT", blank=blank)
    assert set_count.earlier_set(theirs, ("ALEX CLIENT",), "SAM DRIVER") is None
    assert set_count.party_match("LEE OTHER", ["SAM DRIVER"]) == set_count.OTHER
    assert set_count.party_match("Sam  Driver.", ["SAM DRIVER"]) == set_count.SAME


def test_the_firms_style_is_its_sets_majority() -> None:
    assert [set_count.style_of(t) for t in ("ONE", "One", "1", "first")] == ["upper", "title", "digit", None]
    assert [set_count.written(2, s) for s in ("upper", "title", "digit")] == ["TWO", "Two", "2"]


# -- the whole set: fill, gate, determinism, nothing of another matter -------------------


def _matter(files: tuple[bytes, ...] = ()) -> propound.MatterInputs:
    return propound.MatterInputs(MV, _inputs(), files)


def _streams(data: bytes) -> bytes:
    doc = pymupdf.open(stream=data, filetype="pdf")
    out = b""
    for x in range(1, doc.xref_length()):
        out += doc.xref_object(x).encode("latin-1", "replace")
        if doc.xref_is_stream(x):
            out += doc.xref_stream(x) or b""
    return out


def test_each_line_is_filled_gated_and_named(stocked: list[Stocked]) -> None:
    lines = [propound.PlanLine("SAM DRIVER", "person"), propound.PlanLine("ACME HAULING, INC.", "company")]
    a, b = propound.fill_sets(lines, stocked, _matter())
    assert isinstance(a, propound.Filled) and isinstance(b, propound.Filled)
    assert a.name == "Form Interrogatories, Set One - SAM DRIVER.pdf" and a.boxes == PERSON
    assert b.name == "Form Interrogatories, Set One - ACME HAULING, INC.pdf" and b.boxes == COMPANY
    cat = catalog.load()
    d = firm_blank.derive(propound.blank_copy(stocked, "Robin Q Sample").pdf, cat)  # type: ignore[union-attr]
    spec = disc001.spec(cat).with_blank(d.layout)
    read = form_gate.read_fields(a.pdf, d.layout)
    assert read.on == frozenset(PERSON) and read.values["answering_party"] == "SAM DRIVER"
    assert read.values["date"] == "" and read.values["signature_name"] == ""
    assert form_gate.check(
        a.pdf, spec, pf.Planned(d.layout.sha256, {k: v for k, v in read.values.items() if v}, a.boxes)
    ).ok
    assert not propound.marked_as_ours(a.pdf)


def test_the_same_inputs_give_the_same_bytes(stocked: list[Stocked]) -> None:
    line = [propound.PlanLine("SAM DRIVER", "person")]
    (a,) = propound.fill_sets(line, stocked, _matter())
    firm_blank._DERIVED.clear()  # a fresh derivation, as a new run makes
    (b,) = propound.fill_sets(line, stocked, _matter())
    assert isinstance(a, propound.Filled) and isinstance(b, propound.Filled) and a.pdf == b.pdf


def test_no_value_of_a_stocked_matter_reaches_the_new_set(stocked: list[Stocked]) -> None:
    (a,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], stocked, _matter())
    assert isinstance(a, propound.Filled)
    body = _streams(a.pdf)
    assert b"XX-100" in _streams(stocked[0].pdf)  # the falsifier: the stocked copy carries its case number
    for v in [b"XX-100", b"XX-101", b"XX-102", b"PAT DRIVER", b"CLIENT v. DRIVER"]:
        assert v not in body
    lay = firm_blank.derive(a.pdf, catalog.load(), check=False).layout
    assert form_gate.read_fields(a.pdf, lay).values["case_number"] == "XX-9999"  # this matter's own


def test_a_hold_names_codes_and_boxes_never_a_value(stocked: list[Stocked]) -> None:
    (h,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], stocked[1:], _matter())
    assert isinstance(h, Hold) and h.code == pattern.UNSETTLED
    assert "SAM" not in h.why()
    assert h.why().startswith("form_pattern_unsettled: box 2.1, box 2.2, box 2.3,") and h.why().endswith("box 3.7")


# -- no mark of ours in the file's properties ------------------------------------------


def _with_properties(pdf: bytes, info: dict[str, str], xmp: str | None = None) -> bytes:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    doc.set_metadata(info)
    if xmp is not None:
        doc.set_xml_metadata(xmp)
    return bytes(doc.tobytes())


XMP = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:pdf="http://ns.adobe.com/pdf/1.3/">'
    "<xmp:CreatorTool>{tool}</xmp:CreatorTool><pdf:Producer>{producer}</pdf:Producer>"
    "</rdf:Description></rdf:RDF></x:xmpmeta>"
)


def test_a_filled_set_carries_no_mark_of_ours_and_no_properties_at_all(blank: bytes) -> None:
    """A filled set keeps only the form (``form_keep``): no document property
    survives, ours or the served copy's, so none can carry a served matter's text."""
    import dataclasses

    from records_contract.file_marks import property_marks

    cat = catalog.load()
    d = firm_blank.derive(blank, cat)
    planted = _with_properties(
        d.blank,
        {"creator": "SMD Operator", "producer": "Sample Office Suite 7", "author": "smdurgan"},
        XMP.format(tool="python-docx", producer="Sample Office Suite 7"),
    )
    lay = dataclasses.replace(d.layout, sha256=pf.sha256(planted))
    spec = disc001.spec(cat).with_blank(lay)
    with pf.open_pdf(planted) as doc:
        assert pf.marks_in_properties(doc)  # the falsifier: the planted blank does carry marks
    out = pf.fill(planted, spec, {"case_number": "XX-0003"}, PERSON, no_new_id=True)
    with pf.open_pdf(out) as doc:
        meta, xmp = doc.metadata, doc.get_xml_metadata()
        assert pf.marks_in_properties(doc) == []
    assert not any(property_marks(str(v or "")) for v in meta.values())
    assert "python-docx" not in xmp and "SMD" not in xmp and "smdurgan" not in str(meta)
    assert not any(str(v or "").strip() for k, v in meta.items() if k not in ("format", "encryption"))
    assert not (xmp or "").strip()  # the served copy's properties go too: none can carry its matter


def test_a_set_the_operator_fills_reads_as_unmarked(stocked: list[Stocked]) -> None:
    (a,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], stocked, _matter())
    assert isinstance(a, propound.Filled)
    with pf.open_pdf(a.pdf) as doc:
        assert pf.marks_in_properties(doc) == [] and not (doc.get_xml_metadata() or "").strip()
        assert not any(str(v or "").strip() for k, v in doc.metadata.items() if k not in ("format", "encryption"))


# -- the stock tool --------------------------------------------------------------------


#: An invented workspace task home's filing record: one filed file of another task.
OTHER_FILING = {"receipts": {"r1": {"name": "Other.docx", "file_id": "F-9", "sha256": "ab" * 32}}}


def _home(tmp: Path, filed: dict[str, object] = OTHER_FILING, raw: str | None = None) -> Path:
    """A workspace's task homes with one task's ``filed.json`` (invented)."""
    home = tmp / "workrunner-home"
    (home / "job-1").mkdir(parents=True, exist_ok=True)
    (home / "job-1" / "filed.json").write_text(raw if raw is not None else json.dumps(filed), encoding="utf-8")
    return home


def _stock_args(tmp: Path, pdf: bytes, *extra: str, home: Path | None = None, folder: str = "Discovery") -> list[str]:
    src = tmp / "served.pdf"
    src.write_bytes(pdf)
    return [
        "--form",
        str(src),
        "--attorney-name",
        "Robin Q. Sample",
        "--case-class",
        MV,
        "--answering-kind",
        "person",
        "--filed-records",
        str(home or _home(tmp)),
        "--source-folder",
        folder,
        *extra,
    ]


def _check_only(tmp: Path, pdf: bytes, **kw: object) -> dict[str, object]:
    from tasks.library_setup import form_stock

    return form_stock.run(form_stock.parser().parse_args(_stock_args(tmp, pdf, "--check-only", **kw)))  # type: ignore[arg-type]


def test_a_set_the_operator_filed_is_refused_by_its_digest_though_it_carries_no_mark(
    tmp_path: Path, stocked: list[Stocked]
) -> None:
    (ours,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], stocked, _matter())
    assert isinstance(ours, propound.Filled) and not propound.marked_as_ours(ours.pdf)  # no mark to find
    filed = {"files": [{"name": ours.name, "file_id": "F-1", "sha256": pf.sha256(ours.pdf), "bytes": len(ours.pdf)}]}
    assert _check_only(tmp_path, ours.pdf, home=_home(tmp_path, filed))["code"] == "operator_filed"
    # The same record shape as the broker exports a delivered task: its files inside delivery_json.
    row = {"jobs": [{"id": "J-1", "delivery_json": json.dumps(filed)}]}
    export = tmp_path / "broker-export.json"
    export.write_text(json.dumps(row), encoding="utf-8")
    assert _check_only(tmp_path, ours.pdf, home=export)["code"] == "operator_filed"


def _signed(pdf: bytes) -> bytes:
    """The filed set as served: the attorney types the date and a signature line, and saves."""
    cat = catalog.load()
    lay = firm_blank.derive(pdf, cat, check=False).layout
    with pf.open_pdf(pdf) as doc:
        for pi, w in pf.widgets(doc):
            role = lay.role_of(pi, w.field_name)
            if role in ("date", "signature_name"):
                pf.set_widget(w, "December 1, 2026" if role == "date" else "Robin Q. Sample")
        return bytes(doc.tobytes(garbage=3, deflate=True))


def test_a_set_we_filed_then_served_dated_and_signed_is_refused_by_its_fingerprint(
    tmp_path: Path, stocked: list[Stocked]
) -> None:
    (ours,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], stocked, _matter())
    assert isinstance(ours, propound.Filled)
    served = _signed(ours.pdf)
    assert pf.sha256(served) != pf.sha256(ours.pdf)  # not our bytes any more
    lay = firm_blank.derive(served, catalog.load(), check=False).layout
    assert propound.fill_fingerprint(served, lay) == ours.fingerprint  # but the same form
    filed = {
        "files": [
            {
                "name": ours.name,
                "file_id": "F-1",
                "sha256": pf.sha256(ours.pdf),
                propound.FINGERPRINT_KEY: ours.fingerprint,
            }
        ]
    }
    assert _check_only(tmp_path, served, home=_home(tmp_path, filed))["code"] == "operator_filed_signed"
    # A firm copy against the same records is still the firm's.
    assert _check_only(tmp_path, stocked[0].pdf, home=_home(tmp_path, filed))["status"] == "ok"
    # One box changed is another form.
    other = firm_served(PERSON[:-2] + ("4(a)(1)",))
    assert (
        propound.fill_fingerprint(other, firm_blank.derive(other, catalog.load(), check=False).layout)
        != ours.fingerprint
    )


def test_a_firm_copy_is_accepted_against_the_filing_records(tmp_path: Path, stocked: list[Stocked]) -> None:
    assert _check_only(tmp_path, stocked[0].pdf)["status"] == "ok"


@pytest.mark.parametrize("bad", ["unparsable", "missing", "empty_dir", "bad_delivery_json"])
def test_filing_records_that_cannot_be_read_refuse(tmp_path: Path, stocked: list[Stocked], bad: str) -> None:
    if bad == "unparsable":
        home = _home(tmp_path, raw="{not json")
    elif bad == "missing":
        home = tmp_path / "no-such-home"
    elif bad == "empty_dir":
        home = tmp_path / "empty"
        home.mkdir()
    else:
        home = _home(tmp_path, {"id": "J-1", "delivery_json": "{cut off"})
    assert _check_only(tmp_path, stocked[0].pdf, home=home)["code"] == "filing_records_unreadable"


def test_a_copy_in_a_folder_the_operator_delivers_into_is_refused(tmp_path: Path, stocked: list[Stocked]) -> None:
    got = _check_only(tmp_path, stocked[0].pdf, folder="Discovery (Operator 01ABCD)")
    assert got["code"] == "operator_folder"


def test_the_stock_tool_writes_exactly_the_root_writers_directory(
    tmp_path: Path, stocked: list[Stocked], capsys: pytest.CaptureFixture[str]
) -> None:
    from tasks.library_setup import form_stock

    out = tmp_path / "dir"
    args = _stock_args(
        tmp_path,
        stocked[0].pdf,
        "--file-id",
        "LIB-1",
        "--version",
        "v1",
        "--source-file-id",
        "MAT-1",
        "--out",
        str(out),
    )
    assert form_stock.main(args) == 0
    side = json.loads((out / form_stock.SIDECAR).read_text())
    assert set(side) == set(form_stock.SIDECAR_KEYS)
    assert side["revision"] == "2024-01-01" and side["answering_kind"] == "person" and side["form"] == "DISC-001"
    assert (out / form_stock.COPY).read_bytes() == stocked[0].pdf
    assert "XX-100" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "case,code",
    [("operator", "operator_authored"), ("attorney", "form_attorney_mismatch"), ("flat", "form_revision_unknown"),
     ("same_file", "library_file_is_matter_file")],
)  # fmt: skip
def test_the_stock_tool_refuses_and_writes_nothing(
    tmp_path: Path, stocked: list[Stocked], case: str, code: str
) -> None:
    from tasks.library_setup import form_stock

    pdf = stocked[0].pdf
    if case == "operator":
        pdf = _with_properties(stocked[0].pdf, {"creator": "SMD Operator"})  # a set of ours, marked as we once did
    if case == "flat":
        pdf = _pages(["a letter, not the form"])
    out = tmp_path / "dir"
    ids = (
        "--file-id",
        "MAT-1" if case == "same_file" else "LIB-1",
        "--version",
        "v1",
        "--source-file-id",
        "MAT-1",
        "--out",
        str(out),
    )
    args = _stock_args(tmp_path, pdf, *ids)
    if case == "attorney":
        args[args.index("Robin Q. Sample")] = "Jordan Elsewhere"
    assert form_stock.run(form_stock.parser().parse_args(args))["code"] == code
    assert not out.exists()


def test_a_library_of_2008_copies_only_never_fills() -> None:
    """A Rev. 2008 copy is box evidence, never the blank a set is filled on: with
    only 2008 copies stocked (enough of them to decide boxes), nothing is filled."""
    old = court_2008_served(("1.1", "2.1", "4.1", "12.1", "20.1", "4(a)(1)"))
    only_2008 = [_stock(old, "person", revision="2008-01-01")] * 4
    (h,) = propound.fill_sets([propound.PlanLine("SAM DRIVER", "person")], only_2008, _matter())
    assert h == Hold(propound.NO_CURRENT_COPY)
    assert propound.blank_copy(only_2008, "Robin Q Sample") is None


def test_the_court_2008_copy_is_pinned() -> None:
    bc = forms_tool.build_catalog()
    assert pf.sha256(bc.SOURCE_2008.read_bytes()) == bc.SOURCE_2008_SHA256
    assert catalog.load_any(revision=catalog.REV_2008).sha256 == bc.SOURCE_2008_SHA256
    with pytest.raises(catalog.CatalogueError):
        catalog.load(revision=catalog.REV_2008)  # the answering kind and the filler never take it


def test_the_2008_catalogue_equals_a_fresh_build_from_the_court_pdf() -> None:
    bc = forms_tool.build_catalog()
    committed = json.loads(bc.OUTPUT_2008.read_text(encoding="utf-8"))
    assert committed == bc.build(bc.SOURCE_2008, boxes_only=True, output=bc.OUTPUT_2008)
    cat = catalog.load_any(revision=catalog.REV_2008)
    assert len(cat.numbers) == 88 and set(cat.definition_boxes) == {"4(a)(1)", "4(a)(2)"}
    assert set(cat.blanks[cat.sha256].fields) == {"asking_party", "answering_party", "set_number"}
