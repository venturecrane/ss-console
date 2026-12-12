"""Answer key for the chronology written visit first (plan chron-visit-first,
piece 1; ``docs/plans/chron-visit-first/map.md``). Written BEFORE the build, by
an agent that is not the builder, from the plan's "Examples", "Named risks",
"Endings" and "Verification" (Truth 3). Every value is invented; no client text.

The builder makes these pass; a test is changed only when the plan changes,
and then the plan line it encodes is cited in the change. Each test names the
Example / Risk / Truth / critic case it encodes.

THE CONTRACT (plain data; dataclasses or dicts with these attribute names)
---------------------------------------------------------------------------
Input to the cutter is per-file page text as ``windows.pages_of`` reads it:
``[p.N]`` page-mark lines, each followed by that page's text. Files are keyed
by FILE NAME, which is also the file id and the name in a ``=== FILE:`` header
and a ``(FILE: <name>, p. N)`` citation. Dates are ISO ``YYYY-MM-DD``.

``jobs.medchron.visits.cut``
    ``sections(file_text, file_id) -> list[Section]`` in file order.
        Section: ``.file_id``; ``.page`` (first page, int); ``.pages`` (tuple of
        ints); ``.line_range`` ((start, end), end exclusive, indexes into
        ``file_text.splitlines()``); ``.dates`` (frozenset of ISO dates the
        section's heading/service lines state); ``.date`` (the ISO date that
        keys it, or None when code cannot date it); ``.facility`` (str or None);
        ``.text`` (its lines joined).
    ``cut(files, firm_aliases=None, labels=None) -> Cut``
        ``files``: {file name: file text}. ``firm_aliases``: {canonical
        facility: [spellings]} (the firm's ``providers.aliases``); a matched
        letterhead keys the visit by the canonical name. ``labels``: the
        mechanical-tier labeller (``visits.labels.Labeller``), called once per
        file with its record pages; a page's date keys it only by code's
        acceptance (its role, a line of the page printing it that names no
        signature, loss, print or fax, not the date of birth, inside a stay),
        else a page with no opening line of its own goes to ``residual``.
        Cut: ``.visits`` ({(date, facility): Visit}, a plain dict);
        ``.residual`` (list of (file_id, page) left for today's windows).
        Visit: ``.key``; ``.sections`` (kept Sections); ``.set_aside`` (items
        with ``.section`` and ``.cover``, the kept Section that holds it);
        ``.addenda`` (items with ``.text``, the lines one print adds, and
        ``.amends``, the (file_id, page) of the kept page they amend).
    ``recut(c, not_this_visit=(), residual_entries=()) -> Cut``: the one re-cut
        pass. ``not_this_visit``: [{"visit": key, "file_id": f, "page": n}].
        Same-date visits join only on a shared encounter id or at least half
        their 8-word shingles; never on provider name tokens alone.
    ``partition_problems(files, c) -> list[str]``: empty when every non-blank,
        non-page-mark line is in exactly one kept section, one set-aside section
        or one residual page; the stage refuses ($0) when it is not empty.
``jobs.medchron.visits.prints``
    ``choose(sections) -> Prints`` with ``.kept``, ``.set_aside``, ``.addenda``
    (shapes as on Visit), sections all of one visit.
``jobs.medchron.visits.packets``
    ``packets(visit, max_chars) -> list[Packet]``; Packet ``.text`` (the
    request body: ``=== FILE:`` headers and ``[p.N]`` marks), ``.pages`` (set of
    (file_id, page) it cites). ``entry_count(answer_text) -> int`` counts the
    entries in an answer's ``## ENTRIES`` block (an entry opens on a line that
    is only ``MM/DD/YYYY``); ``accepted(answer_text)`` is ``entry_count == 1``.
``jobs.stages.visit_check``
    ``fabrication(entry_paras, pages) -> list[dict]``: ``entry_paras`` are
    paragraphs each ending in ``(FILE: <name>, p. N)``; ``pages`` is
    {(file name, page): text} of the visit's KEPT pages. One dict per problem:
    ``{"para": i, "kind": "number"|"negation"|"finding"|"citation", "item": str,
    "widen_to": [(file, page)] or None}``. A problem with ``widen_to`` is one
    code fixes by widening the citation (a labelled value matched off the cited
    pages); every other problem goes to the repair request.
    ``coverage(entry_text, sections) -> list[str]``: items (clinical values,
    drug names, negated findings) the kept section texts state and the entry
    does not, after normalization; grid lines and home-medication lists are
    never items.

Tests fail with ImportError until the modules exist; that is intended.
"""

from __future__ import annotations


import pytest

from jobs.medchron.update.select import PAGE_MARK

# ---------------------------------------------------------------------------
# Inputs: small in-memory files, as ``windows.pages_of`` reads them
# ---------------------------------------------------------------------------


def doc(*pages: str, first: int = 1) -> str:
    """A file's text: ``[p.N]`` then the page's lines, for each page."""
    return "".join(f"[p.{first + i}]\n{body.strip()}\n" for i, body in enumerate(pages))


def C():
    from jobs.medchron.visits import cut

    return cut


def on(c, date: str) -> list:
    return [v for k, v in c.visits.items() if k[0] == date]


def dates(c) -> set[str]:
    return {k[0] for k in c.visits}


def lines_of(sections) -> set[tuple[str, int]]:
    out = set()
    for s in sections:
        a, b = s.line_range
        out |= {(s.file_id, i) for i in range(a, b)}
    return out


NORTHGATE = {"Northgate Medical Center": ["NORTHGATE MEDICAL CENTER", "Northgate Med Ctr"]}


def ed_page(n: int) -> str:
    return (
        f"NORTHGATE MEDICAL CENTER\nEmergency Department Record (continued)\n"
        f"Reassessment number {n}: patient resting quietly, heart rate {70 + n}, pain score {n % 10} of 10, "
        f"ondansetron {n} mg given as ordered, neck collar check item {n} recorded by nurse station {n}."
    )


def ed_first() -> str:
    return (
        "NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
        "Chief complaint: neck pain after a rear-end collision.\n"
        "HPI: Patient was seen 02/01/2025 at urgent care for neck stiffness and given a soft collar.\n"
        "Reassessment number 1: patient resting quietly, heart rate 71, pain score 1 of 10."
    )


def ed_pages(n: int) -> list[str]:
    return [ed_first(), *(ed_page(k) for k in range(2, n + 1))]


def example1_files() -> dict[str, str]:
    """One ED visit printed in four files, 38 pages: A whole (12), B, C, D reprints of its first pages."""
    a = ed_pages(12)
    return {"ed-a.pdf": doc(*a), "ed-b.pdf": doc(*a[:10]), "ed-c.pdf": doc(*a[:8]), "ed-d.pdf": doc(*a[:8])}


THERAPY_P7 = (
    "DESERT BLOOM PHYSICAL THERAPY\nDaily Treatment Notes\n"
    "Visit 5, 04/02/2025\n"
    "Therapeutic exercise for the cervical spine, 25 minutes. Patient reports pain 6 of 10.\n"
    "Visit 6, 04/09/2025\n"
    "Manual therapy to the upper trapezius, 15 minutes. Patient reports pain 4 of 10."
)


def ct_report() -> str:
    body = " ".join(
        f"Axial slice group {k} through the chest shows normal lung parenchyma with no consolidation in zone {k}."
        for k in range(1, 9)
    )
    return (
        "LAKESIDE IMAGING ASSOCIATES\nCT Chest Report\nExam Date: 03/04/2025\n"
        f"Findings: Lungs are clear. No pneumothorax. Heart size normal. {body}\n"
        "Impression: No acute cardiopulmonary process.\nSigned by R. Example, MD"
    )


CT_ADDENDUM = "ADDENDUM 03/06/2025: 4 mm nodule, right lower lobe."


def all_lines_placed(files: dict[str, str], c) -> None:
    """The partition invariant, checked from outside: every non-blank,
    non-page-mark line in exactly one kept, set-aside or residual place."""
    seen: dict[tuple[str, int], int] = {}
    for v in c.visits.values():
        for key in lines_of(v.sections) | lines_of([x.section for x in v.set_aside]):
            seen[key] = seen.get(key, 0) + 1
    from jobs.medchron.windows import pages_of

    for fid, page in c.residual:
        txt = files[fid]
        lines = txt.splitlines()
        p = next(p for p in pages_of(txt) if p.number == page)
        first = txt[: p.start].count("\n")
        last = txt[: p.end].count("\n")
        for i in range(first, min(last + 1, len(lines))):
            seen[(fid, i)] = seen.get((fid, i), 0) + 1
    for fid, txt in files.items():
        for i, line in enumerate(txt.splitlines()):
            if line.strip() and not PAGE_MARK.match(line):
                assert seen.get((fid, i)) == 1, (fid, i, line, seen.get((fid, i)))


# ---------------------------------------------------------------------------
# Examples 1-8
# ---------------------------------------------------------------------------


def test_example_1_four_prints_of_one_er_visit_cut_to_one_visit_citing_one_print():
    """Example 1: 03/04/2025 at Northgate printed in four files, 38 pages: one
    visit whose kept sections are the 12 pages of one file; 26 pages set aside,
    each with its covering pages; one packet citing only those 12 pages."""
    files = example1_files()
    c = C().cut(files, firm_aliases=NORTHGATE)
    assert list(c.visits) == [("2025-03-04", "Northgate Medical Center")]
    v = c.visits[("2025-03-04", "Northgate Medical Center")]
    kept_pages = {(s.file_id, p) for s in v.sections for p in s.pages}
    assert kept_pages == {("ed-a.pdf", p) for p in range(1, 13)}
    aside = [(x.section.file_id, p) for x in v.set_aside for p in x.section.pages]
    assert len(aside) == 26 and len(set(aside)) == 26
    assert all(x.cover.file_id == "ed-a.pdf" for x in v.set_aside)
    from jobs.medchron.visits import packets as K

    ps = K.packets(v, 1_000_000)
    assert len(ps) == 1
    assert ps[0].pages == {("ed-a.pdf", p) for p in range(1, 13)}
    assert ps[0].text.count("Chief complaint: neck pain") == 1
    all_lines_placed(files, c)
    assert C().partition_problems(files, c) == []


def test_example_2_one_cumulative_therapy_page_is_two_visits_by_line_range():
    """Example 2: page 7 carries "Visit 5, 04/02/2025" and "Visit 6, 04/09/2025":
    two visits, each citing p. 7 for its own lines only."""
    files = {"pt.pdf": doc(THERAPY_P7, first=7)}
    c = C().cut(files)
    assert dates(c) == {"2025-04-02", "2025-04-09"}
    (v5,), (v6,) = on(c, "2025-04-02"), on(c, "2025-04-09")
    assert [s.page for s in v5.sections] == [7] and [s.page for s in v6.sections] == [7]
    assert not lines_of(v5.sections) & lines_of(v6.sections)
    t5 = "\n".join(s.text for s in v5.sections)
    t6 = "\n".join(s.text for s in v6.sections)
    assert "pain 6 of 10" in t5 and "pain 4 of 10" not in t5
    assert "pain 4 of 10" in t6 and "pain 6 of 10" not in t6
    all_lines_placed(files, c)


def test_example_3_a_second_print_adding_an_addendum_gives_the_report_once_and_the_addendum():
    """Example 3: a second print of an imaging report adds "ADDENDUM 03/06/2025: ...":
    the report once, plus the addendum cited to the second print; the addendum's
    date opens no visit."""
    files = {"ct-a.pdf": doc(ct_report()), "ct-b.pdf": doc(ct_report() + "\n" + CT_ADDENDUM)}
    c = C().cut(files)
    assert dates(c) == {"2025-03-04"}
    (v,) = c.visits.values()
    assert [s.file_id for s in v.sections] == ["ct-a.pdf"]
    assert any("4 mm nodule" in a.text for a in v.addenda)
    assert all(a.amends[0] == "ct-a.pdf" for a in v.addenda)
    from jobs.medchron.visits import packets as K

    (p,) = K.packets(v, 1_000_000)
    assert p.text.count("Lungs are clear") == 1
    assert p.text.count("4 mm nodule") == 1
    assert ("ct-b.pdf", 1) in p.pages  # the addendum is cited to the print that carries it


def test_example_4_two_lakeside_facilities_on_one_date_stay_two_visits_through_the_recut():
    """Example 4 (and the critic case): "Lakeside Urgent Care" and "Lakeside
    Imaging Associates" on 05/10/2025 are two visits; the shared name tokens
    never join them, at the cut or at the re-cut."""
    files = {
        "uc.pdf": doc("LAKESIDE URGENT CARE\nProgress Note\nDate of Service: 05/10/2025\n"
                      "Wrist pain after a fall on an outstretched hand. Splint applied."),
        "img.pdf": doc("LAKESIDE IMAGING ASSOCIATES\nRadiology Report\nExam Date: 05/10/2025\n"
                       "Three views of the left wrist. Soft tissue swelling over the radial styloid."),
    }  # fmt: skip
    c = C().cut(files)
    vs = on(c, "2025-05-10")
    assert len(vs) == 2
    facs = sorted(v.key[1].lower() for v in vs)
    assert "imaging" in facs[0] and "urgent" in facs[1]
    assert len(on(C().recut(c), "2025-05-10")) == 2


def Reader(*dates: tuple[str, str]):
    """A labeller answering every page with the same (date, role) rows; records the files it read."""
    from jobs.medchron.visits import labels as L

    class Same(L.Labeller):
        def answers(self, f, batch):
            self.files = [*getattr(self, "files", []), f["id"]]
            rows = [{"d": d, "r": role} for d, role in dates]
            return {pg.number: {"page": pg.number, "dates": rows} for pg in batch}

    return Same()


def test_example_7_a_label_date_printed_only_in_a_signature_is_refused_and_the_page_is_residual():
    """Example 7: the labeller calls 02/11/2025 the service date of a page that
    prints it only in its signature: refused; the page goes to a residual
    window as today. Code labels each file's record pages once."""
    files = {"pt-misc.pdf": doc("Home exercise review\nPatient performed chin tucks and scapular retraction "
                                "with good form.\nElectronically signed by J. Roe, PT 02/11/2025")}  # fmt: skip
    reader = Reader(("02/11/2025", "service"))
    c = C().cut(files, labels=reader)
    assert reader.files == ["pt-misc.pdf"]
    assert c.visits == {}
    assert ("pt-misc.pdf", 1) in c.residual
    all_lines_placed(files, c)


def test_example_7b_a_date_in_a_sentence_the_reader_calls_the_loss_date_is_refused():
    """Example 7 (plan "Sections code cannot date"): a date in a sentence keys nothing by its role."""
    files = {"note.pdf": doc("Patient states the pain began 02/11/2025 while lifting boxes at work.\n"
                             "Range of motion limited in rotation.")}  # fmt: skip
    c = C().cut(files, labels=Reader(("02/11/2025", "loss")))
    assert c.visits == {} and ("note.pdf", 1) in c.residual


# ---------------------------------------------------------------------------
# Named risks 1-11
# ---------------------------------------------------------------------------


def test_risk_1_not_this_visit_on_an_undated_continuation_keeps_the_lines_in_the_visit_and_its_coverage():
    """Risk 1: a writer's NOT-THIS-VISIT row moves a whole section only when code
    finds a heading date of another visit on it; an undated continuation page
    stays in its visit (and so in that visit's coverage)."""
    files = {"ed-a.pdf": doc(*ed_pages(3), "Patient ambulating in hallway, steady gait, tolerating fluids.")}
    c = C().cut(files, firm_aliases=NORTHGATE)
    key = ("2025-03-04", "Northgate Medical Center")
    before = lines_of(c.visits[key].sections)
    c2 = C().recut(c, not_this_visit=[{"visit": key, "file_id": "ed-a.pdf", "page": 4}])
    assert list(c2.visits) == [key]
    assert lines_of(c2.visits[key].sections) == before
    assert ("ed-a.pdf", 4) in {(s.file_id, p) for s in c2.visits[key].sections for p in s.pages}


def test_risk_2_one_facility_named_two_ways_is_one_visit_by_alias_or_by_the_recut():
    """Risk 2: one facility named two ways in two exports. With the firm's
    aliases it is one visit at the cut; without, two at the cut and one after
    the re-cut, joined on the shared encounter id."""
    files = {
        "export-1.pdf": doc("NORTHGATE MEDICAL CENTER\nPhysician Note\nDate of Service: 03/04/2025\nCSN: 55501234\n"
                            "Cervical strain. Discharged with a soft collar and a work note."),
        "export-2.pdf": doc("Northgate Med Ctr\nNursing Note\nDate of Service: 03/04/2025\nCSN: 55501234\n"
                            "Ice pack applied to the posterior neck, patient education completed."),
    }  # fmt: skip
    assert len(on(C().cut(files, firm_aliases=NORTHGATE), "2025-03-04")) == 1
    c = C().cut(files)
    joined = on(C().recut(c), "2025-03-04")
    assert len(joined) == 1
    assert {s.file_id for s in joined[0].sections} == {"export-1.pdf", "export-2.pdf"}


def test_risk_3_a_date_in_an_hpi_sentence_opens_no_section():
    """Risk 3: "seen 02/01/2025 at urgent care" in an HPI sentence opens nothing."""
    files = {"ed-a.pdf": doc(*ed_pages(2))}
    c = C().cut(files, firm_aliases=NORTHGATE)
    assert dates(c) == {"2025-03-04"}
    assert all("2025-02-01" not in s.dates for s in C().sections(files["ed-a.pdf"], "ed-a.pdf"))


def test_risk_5_a_long_hospital_day_splits_by_section_and_reprints_stay_in_one_part():
    """Risk 5: a hospital day too large for one request splits at section
    boundaries; every kept section is in exactly one part; a print overlapping
    another by at least half its shingles (kept whole, not contained) rides in
    the same part; no part passes the size."""

    def note(k: int, lines: list[str]) -> str:
        return "SAGUARO GENERAL HOSPITAL\nProgress Note\nDate of Service: 06/01/2025\n" + "\n".join(lines)

    def body(k: int) -> list[str]:
        return [f"marker{k:02d} line {j}: observation {k}-{j} of the cervical exam, strength {k + j} of five, "
                f"reflex grade {j} noted by resident {k}." for j in range(10)]  # fmt: skip

    files = {f"note-{k:02d}.pdf": doc(note(k, body(k))) for k in range(30)}
    reprint = body(7)[:6] + [f"altered line {j}: a different finding {j} written on the later print only."
                             for j in range(4)]  # fmt: skip
    files["note-07-print2.pdf"] = doc(note(7, reprint))
    c = C().cut(files)
    (v,) = c.visits.values()
    from jobs.medchron.visits import packets as K

    limit = 4 * len(files["note-00.pdf"]) + 400
    ps = K.packets(v, limit)
    assert len(ps) > 1
    assert all(len(p.text) <= limit for p in ps)
    for k in range(30):
        assert sum(f"marker{k:02d} line 9" in p.text for p in ps) == 1, k
    (home,) = [p for p in ps if "marker07 line 0" in p.text]
    assert "altered line 0" in home.text


def test_risk_6_a_whole_file_that_is_a_reprint_is_set_aside_page_by_page_with_covers():
    """Risk 6: a whole file that is a reprint has every page set aside with a
    named cover (and none residual), so coverage.py's new rule row names it."""
    files = example1_files()
    c = C().cut(files, firm_aliases=NORTHGATE)
    (v,) = c.visits.values()
    aside_b = {p for x in v.set_aside if x.section.file_id == "ed-b.pdf" for p in x.section.pages}
    assert aside_b == set(range(1, 11))
    assert not [r for r in c.residual if r[0] == "ed-b.pdf"]


def test_risk_11_two_same_day_encounters_at_one_facility_are_one_visit_both_stated_in_order():
    """Risk 11: ED morning and a return that evening at one facility are one
    visit (the standard grain), both sections kept (neither merged away), and
    ordered in the packet by encounter id then time, whatever the file order."""
    files = {
        "evening.pdf": doc("NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
                           "CSN: 1002\nArrival 19:40. Returned with worsening headache. CT head negative."),
        "morning.pdf": doc("NORTHGATE MEDICAL CENTER\nEmergency Department Record\nDate of Service: 03/04/2025\n"
                           "CSN: 1001\nArrival 08:15. Neck pain after a collision. Soft collar applied."),
    }  # fmt: skip
    c = C().cut(files, firm_aliases=NORTHGATE)
    (v,) = c.visits.values()
    assert {s.file_id for s in v.sections} == {"evening.pdf", "morning.pdf"} and not v.set_aside
    from jobs.medchron.visits import packets as K

    (p,) = K.packets(v, 1_000_000)
    assert p.text.index("Arrival 08:15") < p.text.index("Arrival 19:40")


# ---------------------------------------------------------------------------
# Truth 3 and the critic cases: what opens a section, and what keys it
# ---------------------------------------------------------------------------


def stay_files() -> dict[str, str]:
    banner = "SAGUARO GENERAL HOSPITAL\nAdmission Date: 02/28/2025   Discharge Date: 03/03/2025"
    return {"stay.pdf": doc(
        f"{banner}\nProgress Note\nDate of Service: 03/01/2025\nAuthor: K. Example, MD\n"
        "Seen on rounds, neck pain improving, ambulating with assistance.\nNext visit: 04/16/2025\n"
        "Electronically signed by Dr. X 03/06/2025",
        f"{banner}\nProgress Note\nDate of Service: 03/02/2025\nAuthor: K. Example, MD\n"
        "Tolerating diet, pain controlled on oral medication.",
        f"{banner}\nNursing Note\nDate of Service: 03/02/2025\nVitals stable overnight, patient slept well.",
        f"{banner}\nDischarge Summary\nDate of Service: 03/03/2025\n"
        "Discharged home in stable condition with a cervical collar.",
    )}  # fmt: skip


def test_truth_3_an_inpatient_stay_is_one_visit_per_calendar_day_and_its_banner_keys_nothing():
    """Truth 3: one visit per calendar day; the stay banner (Admission / Discharge
    Date in the page header) never keys a section; "Next visit:" and a signature
    date open nothing."""
    files = stay_files()
    c = C().cut(files)
    assert dates(c) == {"2025-03-01", "2025-03-02", "2025-03-03"}
    assert len(on(c, "2025-03-02")) == 1
    all_lines_placed(files, c)
    assert C().partition_problems(files, c) == []


def test_critic_next_visit_line_opens_nothing():
    """Critic: "Next visit: 04/16/2025" opens nothing."""
    files = {"pcp.pdf": doc("MESA FAMILY PRACTICE\nOffice Visit\nDate of Service: 03/20/2025\n"
                            "Neck stiffness improving with home exercise.\nNext visit: 04/16/2025\n"
                            "Continue current plan.")}  # fmt: skip
    c = C().cut(files)
    assert dates(c) == {"2025-03-20"}
    (s,) = C().sections(files["pcp.pdf"], "pcp.pdf")
    assert s.date == "2025-03-20"


def test_critic_a_signature_date_opens_nothing():
    """Critic: "Electronically signed by Dr. X 03/06/2025" opens nothing."""
    files = {"pcp.pdf": doc("MESA FAMILY PRACTICE\nOffice Visit\nDate of Service: 03/04/2025\n"
                            "Neck pain 5 of 10.\nElectronically signed by Dr. X 03/06/2025")}  # fmt: skip
    assert dates(C().cut(files)) == {"2025-03-04"}
    assert len(C().sections(files["pcp.pdf"], "pcp.pdf")) == 1


@pytest.mark.parametrize("spelled", ["2025-03-04", "03-04-2025", "March 4, 2025", "03/04/2025"])
def test_critic_every_spelling_of_a_date_keys_the_same_visit(spelled):
    """Critic: 2025-03-04, 03-04-2025 and March 4, 2025 key one visit with 03/04/2025."""
    text = f"MESA SPINE CLINIC\nOffice Visit\nDate of Service: {spelled}\nNeck pain 5 of 10."
    (s,) = C().sections(doc(text), "spine.pdf")
    assert s.date == "2025-03-04"


def test_critic_three_spellings_in_three_files_are_one_visit():
    files = {
        f"spine-{i}.pdf": doc(f"MESA SPINE CLINIC\nOffice Visit\nDate of Service: {d}\nDistinct finding number {i}.")
        for i, d in enumerate(["2025-03-04", "03-04-2025", "March 4, 2025"])
    }
    c = C().cut(files)
    assert dates(c) == {"2025-03-04"} and len(c.visits) == 1
    (v,) = c.visits.values()
    assert len(v.sections) == 3


def test_critic_a_packet_answer_with_two_entries_is_not_accepted():
    """Critic / ending "Held, map": an answer must hold exactly one entry."""
    from jobs.medchron.visits import packets as K

    one = ("## ENTRIES\n03/04/2025\nNorthgate Medical Center | History\nHistory\n"
           "Neck pain after a collision. (FILE: ed-a.pdf, p. 1)\n\n## INDEX\n"
           "2025-03-04 | Northgate Medical Center | -- | ed-a.pdf\n")  # fmt: skip
    two = one.replace("\n\n## INDEX", "\n\n03/04/2025\nNorthgate Medical Center | Exam\nExam\n"
                      "Tender over C5. (FILE: ed-a.pdf, p. 2)\n\n## INDEX")  # fmt: skip
    none = "## ENTRIES\nnone in this chunk\n\n## INDEX\n"
    assert (K.entry_count(one), K.accepted(one)) == (1, True)
    assert (K.entry_count(two), K.accepted(two)) == (2, False)
    assert (K.entry_count(none), K.accepted(none)) == (0, False)


# ---------------------------------------------------------------------------
# Fabrication critic cases (``visit_check.fabrication``)
# ---------------------------------------------------------------------------


def unfixable(problems: list[dict]) -> list[dict]:
    return [p for p in problems if not p.get("widen_to")]


# ---------------------------------------------------------------------------
# Coverage (``visit_check.coverage``)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Prints (``visits.prints.choose``) and the partition invariant
# ---------------------------------------------------------------------------


def test_prints_two_different_scans_of_one_note_are_both_kept_whole():
    """Plan 2: everything not held by a kept section is kept whole; correctness
    comes from the single request, set-aside only saves tokens."""
    from jobs.medchron.visits import prints as P

    a = "MESA SPINE CLINIC\nOffice Visit\nDate of Service: 03/04/2025\nNeck pain 5 of 10. Tender at C5."
    b = "MESA SPINE CLINIC\nOffice Visit\nDate of Service: 03/04/2025\nNeck pa1n 5 of l0. Tender at CS. Spasm noted."
    sa = C().sections(doc(a), "scan-a.pdf")
    sb = C().sections(doc(b), "scan-b.pdf")
    got = P.choose([*sa, *sb])
    assert {s.file_id for s in got.kept} == {"scan-a.pdf", "scan-b.pdf"} and not got.set_aside


def test_prints_the_kept_print_is_the_one_with_most_text_and_ties_go_to_file_order():
    from jobs.medchron.visits import prints as P

    full = ed_first()
    s1 = C().sections(doc(full), "first.pdf")
    s2 = C().sections(doc(full), "second.pdf")
    got = P.choose([*s1, *s2])
    assert [s.file_id for s in got.kept] == ["first.pdf"]
    assert [(x.section.file_id, x.cover.file_id) for x in got.set_aside] == [("second.pdf", "first.pdf")]


def test_the_partition_invariant_reports_a_lost_section():
    """Ending "Refused, visit_cut": a line in no kept, set-aside or residual place is a problem."""
    files = stay_files()
    c = C().cut(files)
    assert C().partition_problems(files, c) == []
    c.visits.pop(next(iter(c.visits)))
    assert C().partition_problems(files, c)


@pytest.mark.parametrize(
    "build",
    [example1_files, stay_files, lambda: {"pt.pdf": doc(THERAPY_P7, first=7)},
     lambda: {"ct-a.pdf": doc(ct_report()), "ct-b.pdf": doc(ct_report() + "\n" + CT_ADDENDUM)}],
    ids=["example1", "stay", "therapy", "addendum"],
)  # fmt: skip
def test_every_line_of_every_fixture_is_placed_exactly_once(build):
    files = build()
    all_lines_placed(files, C().cut(files, firm_aliases=NORTHGATE))
