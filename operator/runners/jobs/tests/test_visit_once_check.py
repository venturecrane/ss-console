"""The code half of `visit_once` (``stages/visit_once_check``): values in every
spelling, the invented test, rule 5, the code check, compose and the net.
Every name, date and value here is invented."""

from __future__ import annotations

from jobs.stages import merge_falsify as mf, visit_once_check as C

HD = mf.Headings(("Patient Complaints & Limitations", "HPI & Prior Medical History", "Medical Diagnoses",
                  "Treatment Recommendations", "All Other Information"))  # fmt: skip


def _pool(text: str) -> set[str]:
    return C.key_pool(text)


def test_a_time_in_three_spellings_is_one_value():  # risk 3
    a, b, c = (C.number_keys(t) for t in ("given at 1430", "given at 14:30", "given at 2:30 PM"))
    assert a[0] & b[0] and b[0] & c[0] and a[0] & c[0]
    assert not (C.number_keys("given at 3:45 PM")[0] & _pool("given 1430"))


def test_dates_and_thousands_in_every_spelling_are_one_value():
    for x, y in (("December 30, 2024", "12/30/24"), ("2024-12-30", "12/30/2024"), ("30 Dec 2024", "12/30/2024")):
        assert C.number_keys(x)[0] & _pool(y), (x, y)
    assert C.number_keys("platelets 1,200")[0] & _pool("platelets 1200")


def test_a_sentence_stating_a_number_on_no_cited_page_is_invented():  # risk 3
    pages = {(4, 12): "Medication administered at 1430 by nursing."}
    assert not C.invented("Medication given at 2:30 PM.", [(4, 12)], pages)
    assert C.invented("Medication given at 3:45 PM.", [(4, 12)], pages)
    assert not C.invented("Medication given.", [(4, 12)], pages)


def test_a_time_never_keys_as_a_bare_number():  # review finding 1
    assert C.invented("Glucose 145.", [(4, 1)], {(4, 1): "Insulin given at 1:45."})
    assert not C.invented("Glucose 145.", [(4, 1)], {(4, 1): "Glucose 145 at 1:45."})
    # "8:00" with no AM/PM is 08:00 only: never 20:00, never the number 2000
    assert C.number_keys("seen at 8:00")[0] & _pool("seen at 0800")
    assert not (C.number_keys("seen at 8:00")[0] & _pool("seen at 8:00 PM"))
    # a bare four-digit number is a number; a time only beside "at", "@" or "hrs"
    assert not (C.number_keys("given 1430")[0] & _pool("given at 2:30 PM"))
    for cued in ("given at 1430", "given @1430", "given 1430 hrs", "given 1430h"):
        assert C.number_keys(cued)[0] & _pool("given 2:30 PM"), cued
    union = _HEAD + "IV fluids 2000 mL, seen at 8:00. (Exhibit 2 - p. 4)\n"
    final = _HEAD + "IV fluids, seen at 8:00. (Exhibit 2 - p. 4)\n"
    assert C.missing(C.parse_entry(union, HD), final).paras["P1"].numbers == ["2000"]


_HEAD = "01/05/2026\nExample Clinic | Treatment Recommendations\n\n"


def test_the_code_check_reads_each_union_paragraph_against_the_final_paragraphs_citing_its_pages():  # finding 2
    union = _HEAD + "Ondansetron 4 mg IV. (Exhibit 1 - p. 12)\n\nMorphine 4 mg IV at 0810. (Exhibit 1 - p. 14)\n"
    final = _HEAD + "Seen in the emergency room. (Exhibit 1 - p. 12)\n\nMorphine 4 mg IV at 0810. (Exhibit 1 - p. 14)\n"
    e = C.parse_entry(union, HD)
    m = C.missing(e, final)
    assert list(m.paras) == ["P1"] and m.paras["P1"].numbers == ["4"]
    assert [p.pid for p in C.put_back(e, m, {}, set())] == ["P1"]
    # one paragraph stating a value twice needs it twice
    twice = C.parse_entry(_HEAD + "Ondansetron 4 mg IV and morphine 4 mg IV. (Exhibit 1 - p. 12)\n", HD)
    assert C.missing(twice, _HEAD + "Morphine 4 mg IV. (Exhibit 1 - p. 12)\n").paras["P1"].numbers == ["4"]
    assert not C.missing(twice, _HEAD + "Ondansetron 4 mg IV, morphine 4 mg IV. (Exhibit 1 - p. 12)\n")
    # a negation kept elsewhere in the entry does not keep this paragraph's
    neg = C.parse_entry(_HEAD + "No chest pain. (Exhibit 1 - p. 5)\n\nNo fever. (Exhibit 1 - p. 6)\n", HD)
    m = C.missing(neg, _HEAD + "Chest pain. (Exhibit 1 - p. 5)\n\nNo fever. (Exhibit 1 - p. 6)\n")
    assert list(m.paras) == ["P1"] and m.paras["P1"].tokens == {"no"}
    # three write-ups of one page stating one value are kept by one final statement of it
    rep3 = C.parse_entry(_HEAD + "\n\n".join(f"Pain 6 of 10, note {k}. (Exhibit 1 - p. 3)" for k in "abc") + "\n", HD)
    assert not C.missing(rep3, _HEAD + "Pain 6 of 10, notes a to c. (Exhibit 1 - p. 3)\n")


def test_the_code_check_finds_a_lost_number_word_and_page():
    union = (
        "01/05/2026\nExample Clinic | Medical Diagnoses\n\nNo fracture of the left wrist, pain 6 of 10. (Exhibit 2 - p. 4)\n\n"
        "Plan reviewed. (Exhibit 2 - p. 5)\n"
    )
    final = "01/05/2026\nExample Clinic | Medical Diagnoses\n\nFracture of the wrist, pain 6. (Exhibit 2 - p. 4)\n"
    e = C.parse_entry(union, HD)
    m = C.missing(e, final)
    assert {"no", "left"} <= m.paras["P1"].tokens and (2, 5) in m.pages and m.paras["P1"].numbers
    back = C.put_back(e, m, {}, set())
    assert [p.pid for p in back] == ["P1", "P2"]
    assert C.falsified(union, final) == "a citation of the union entry is missing"


def test_compose_joins_equal_citations_and_one_exhibits_pages():
    items = [
        C.Item("Neck pain 6 of 10.", frozenset({(4, 3), (4, 15), (4, 27)}), order=0),
        C.Item("Pain worse at night.", frozenset({(4, 3), (4, 15), (4, 27)}), order=1),
        C.Item("Started a muscle relaxant.", frozenset({(6, 2)}), order=2),
    ]
    out = C.compose("01/05/2026", "Example Clinic", {"HPI & Prior Medical History": items}, HD)
    assert out.splitlines()[1] == "Example Clinic | HPI & Prior Medical History"
    assert "Neck pain 6 of 10. Pain worse at night. (Exhibit 4 - p. 3, 15, 27)" in out
    assert "Started a muscle relaxant. (Exhibit 6 - p. 2)" in out
    assert C.parse_entry(out, HD).paras[0].cites.pages == {(4, 3), (4, 15), (4, 27)}


def test_headings_in_canonical_order_and_put_back_paragraphs_stay_whole():
    raw = "Vitals recorded by nursing staff at intake. (Exhibit 3 - p. 9)"
    out = C.compose(
        "01/05/2026",
        "Example Clinic",
        {
            "All Other Information": [C.Item(raw, frozenset({(3, 9)}), raw=True)],
            "Medical Diagnoses": [C.Item("Cervical strain.", frozenset({(3, 2)}))],
        },
        HD,
    )
    lines = [ln for ln in out.splitlines() if ln]
    assert lines[1].endswith("| Medical Diagnoses") and "All Other Information" in lines
    assert raw in lines


def test_cross_heading_repeats_are_counted():
    text = (
        "01/05/2026\nExample Clinic | Medical Diagnoses\n\nNeck pain rated 6 of 10 today. (Exhibit 1 - p. 1)\n\n"
        "All Other Information\n\nNeck pain rated 6 of 10 today again. (Exhibit 1 - p. 2)\n"
    )
    assert C.cross_heading_repeats(text, HD) == 1


def test_a_fact_date_reads_in_both_spellings():  # risk 1
    assert C.norm_date("12/31/2025") == C.norm_date("2025-12-31") == "2025-12-31"
    assert C.norm_date("") == ""
    assert C.norm_date("late December").startswith("?")
