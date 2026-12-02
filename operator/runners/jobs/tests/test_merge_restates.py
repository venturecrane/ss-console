"""A visit is stated once: the merge collapses a sentence another fragment of
the same entry and heading already states, and keeps every fact and every
citation. The ANSWER KEY for "PR 1, the collapse" (plan: chron-visit-once),
written before the code. All names, pages and values are invented.

THE CONTRACT these tests assume (the builder exposes exactly this):

  merge_falsify.restates(b: str, a: str, same_source: bool) -> bool
      True when sentence `b` may be dropped because sentence `a` states it.
      `b` and `a` are single sentences of prose (citations, if present, are
      ignored). `same_source` is True only when every page `b`'s paragraph
      cites has an identical page-text partner among the pages `a`'s
      paragraph cites (tier 2); False is tier 1 only.
        * Guards on every drop: the same negation words ("no", "not",
          "denies", ...), the same laterality words ("left", "right", ...),
          the same polarity words; the same `values.numbers` (clock times and
          years count).
        * Tier 1: equal normalised text, or `same_fact`, or `b` contained in
          `a` on WHOLE-TOKEN boundaries. Never a character substring.
        * Tier 2 (same_source only): every content word of `b` is in `a`.
          100%, no slack.
        * A sentence carrying a dose, vital or lab (`values.clinical_values`
          non-empty) drops only under tier 2.

  merge.merge_cluster(cluster, hd, *, force=False, pages=None)
  merge.merge_all(clusters_text, hd, pages=None)
  merge.salvage_entry(cluster, hd, pages=None)
      `pages`: Mapping[int, Sequence[str]], exhibit number -> that exhibit's
      page texts in order (index 0 is page 1). None, a missing exhibit or a
      page out of range means "no page text": tier 1 only for that pair. A
      page whose text signature (`exhibit_merge.text_sig`) occurs more than
      once in its own exhibit (a fax cover, a rights page) is never a partner.
      Collapse is per sentence (`entry_lines.line_sentences`) within one entry
      and heading, and also within a cluster of ONE fragment. A dropped
      sentence's citation is placed directly after the sentence that survives
      it, so every survivor's citations cover both sources.

  merge_falsify.restated_lost(clusters_text, merged_text, hd) -> list[str]
      The independent falsifier (it does not call `restates`). One line per
      dropped sentence whose numbers or content words are not all carried by a
      surviving sentence of the same entry that bears the dropped sentence's
      citation; [] when nothing was lost. `merge_falsify.check` returns a
      non-zero rc and includes these lines in its report when it is non-empty,
      and returns 0 for a correct collapse.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from jobs.medchron import config as config_mod
from jobs.medchron.update.entry_lines import line_sentences
from jobs.stages import merge as merge_stage, merge_falsify as mf
from jobs.stages.assemble import norm_provider
from test_compose_stages import firm_headings  # noqa: F401 - pytest fixture, used by the hd fixture below

C = "Patient Complaints & Limitations"
DX = "Medical Diagnoses"
OTHER = "All Other Information"
E1 = "(Exhibit 1 - p. 42)"
E2 = "(Exhibit 2 - p. 819)"

ED_PAGE = (
    "EXAMPLE HOSPITAL EMERGENCY DEPARTMENT. Patient seen after a fall from a step stool. "
    "Chief complaint chest pain. Triage blood pressure recorded. Plan observe and reassess."
)
FAX = "FAX COVER SHEET. Example Records Service. Confidential health information enclosed. Pages to follow."


@pytest.fixture
def hd(firm_headings: Path) -> mf.Headings:
    return mf.Headings.from_config(config_mod.load(str(firm_headings)))


# ---- fixture builders --------------------------------------------------------------
def _pages(sizes: dict[int, int], same: dict[tuple[int, int], str] | None = None) -> dict[int, list[str]]:
    """Every page a distinct invented text, except the (exhibit, page) cells
    named in `same`."""
    out = {
        ex: [f"Exhibit {ex} page {p}: an unrelated invented record line, unique to this page." for p in range(1, n + 1)]
        for ex, n in sizes.items()
    }
    for (ex, p), text in (same or {}).items():
        out[ex][p - 1] = text
    return out


def _frag(paras: list[tuple[str, str]], date: str, provider: str) -> str:
    out = [f"{date[5:7]}/{date[8:10]}/{date[:4]}", f"{provider} | {paras[0][0]}", ""]
    cur = paras[0][0]
    for h, p in paras:
        if h != cur:
            out += [h, ""]
            cur = h
        out += [p, ""]
    return "\n".join(out).rstrip()


def _cluster(frags: list[list[tuple[str, str]]], date: str = "2026-03-14", provider: str = "Example Hospital") -> str:
    n = len(frags)
    head = f"##### CLUSTER {date} | {norm_provider(provider)} ({n} fragment{'s' if n != 1 else ''})\n"
    return head + "\n---FRAGMENT-BREAK---\n".join(_frag(f, date, provider) for f in frags) + "\n\n"


def _pair(a: str, b: str, *, identical: bool, heading: str = C) -> tuple[str, dict[int, list[str]]]:
    """Sentence `a` cited to Exhibit 1 p. 42, sentence `b` to Exhibit 2 p. 819,
    one heading; the two pages identical copies or not."""
    src = _cluster([[(heading, f"{a} {E1}")], [(heading, f"{b} {E2}")]])
    same = {(1, 42): ED_PAGE, (2, 819): ED_PAGE} if identical else {}
    return src, _pages({1: 60, 2: 820}, same)


def _merge(src: str, hd: mf.Headings, pages, *, force: bool = False) -> str:
    parsed = mf.parse_clusters(src)
    assert len(parsed) == 1
    text, reasons = merge_stage.merge_cluster(parsed[0], hd, force=force, pages=pages)
    assert text is not None and reasons == [], reasons
    return text


def _sentences(entry: str, hd: mf.Headings) -> list[tuple[str, set[str]]]:
    """(normalised prose, effective citations) per sentence of an entry's body.
    A sentence with no citation of its own is covered by the next citation in
    its paragraph, which is how a reader attributes it."""
    out: list[tuple[str, set[str]]] = []
    for line in entry.splitlines()[2:]:
        line = line.strip()
        if not line or hd.is_structural(line):
            continue
        pending: list[str] = []
        for s in line_sentences(line):
            cites = {mf.norm_cite(c) for c in mf.CITE.findall(s)}
            pending.append(mf.norm_text(mf.CITE.sub("", s)))
            if cites:
                out += [(p, set(cites)) for p in pending]
                pending = []
        out += [(p, set()) for p in pending]
    return out


def _count(entry: str, hd: mf.Headings, sentence: str) -> int:
    return Counter(p for p, _ in _sentences(entry, hd))[mf.norm_text(sentence)]


def _cites_of(entry: str, hd: mf.Headings, sentence: str) -> set[str]:
    hits = [c for p, c in _sentences(entry, hd) if p == mf.norm_text(sentence)]
    assert len(hits) == 1, (sentence, entry)
    return hits[0]


def _assert_falsifier_passes(src: str, entry: str, hd: mf.Headings) -> None:
    rc, rep = mf.check(src, entry, hd)
    assert rc == 0, rep
    assert mf.restated_lost(src, entry, hd) == []


# ---- 1. one visit printed in two exhibits --------------------------------------------
def test_a_visit_printed_in_two_exhibits_is_stated_once_with_both_citations(hd: mf.Headings) -> None:
    para = "Chief complaint: chest pain after a fall. Triage BP 150/90."
    src = _cluster([[(C, f"{para} {E1}")], [(C, f"{para} {E2}")]])
    pages = _pages({1: 60, 2: 820}, {(1, 42): ED_PAGE, (2, 819): ED_PAGE})
    entry = _merge(src, hd, pages)
    for s in ("Chief complaint: chest pain after a fall.", "Triage BP 150/90."):
        assert _count(entry, hd, s) == 1, entry
        assert _cites_of(entry, hd, s) >= {E1, E2}, f"{s!r} must carry both sources: {entry}"
    _assert_falsifier_passes(src, entry, hd)
    # the same through merge_all
    _, code, route = merge_stage.merge_all(src, hd, pages=pages)
    assert route == [] and code[1] == entry


def test_without_page_text_only_tier_one_applies(hd: mf.Headings) -> None:
    """No page text: the plain sentence still collapses (tier 1), the vital
    does not (a dose, vital or lab collapses only between identical copies)."""
    para = "Chief complaint: chest pain after a fall. Triage BP 150/90."
    src = _cluster([[(C, f"{para} {E1}")], [(C, f"{para} {E2}")]])
    entry = _merge(src, hd, None)
    assert _count(entry, hd, "Chief complaint: chest pain after a fall.") == 1, entry
    assert _cites_of(entry, hd, "Chief complaint: chest pain after a fall.") >= {E1, E2}
    assert _count(entry, hd, "Triage BP 150/90.") == 2, entry
    _assert_falsifier_passes(src, entry, hd)


def test_a_citation_moved_onto_a_survivor_sits_right_after_it(hd: mf.Headings) -> None:
    """B restates only the FIRST sentence of A's paragraph: B's citation goes
    after that sentence, and the sentence keeps A's citation too."""
    a = f"Chief complaint: chest pain after a fall. Triage BP 150/90. {E1}"
    b = f"Chief complaint: chest pain after a fall. {E2}"
    src = _cluster([[(C, a)], [(C, b)]])
    entry = _merge(src, hd, _pages({1: 60, 2: 820}))
    assert _count(entry, hd, "Chief complaint: chest pain after a fall.") == 1, entry
    assert _cites_of(entry, hd, "Chief complaint: chest pain after a fall.") >= {E1, E2}, entry
    assert E1 in _cites_of(entry, hd, "Triage BP 150/90.")
    _assert_falsifier_passes(src, entry, hd)


# ---- 2. a reprint with an addendum ----------------------------------------------------
def test_a_reprint_with_an_addendum_states_the_visit_once_and_keeps_the_addendum(hd: mf.Headings) -> None:
    a = f"Chest pain evaluated. ECG normal sinus rhythm. {E1}"
    b = f"Chest pain evaluated. ECG normal sinus rhythm. Troponin 0.04 ng/mL. {E2}"
    src = _cluster([[(C, a)], [(C, b)]])
    pages = _pages({1: 60, 2: 820}, {(1, 42): ED_PAGE, (2, 819): ED_PAGE + " ADDENDUM: troponin resulted."})
    entry = _merge(src, hd, pages)
    for s in ("Chest pain evaluated.", "ECG normal sinus rhythm."):
        assert _count(entry, hd, s) == 1, entry
        assert _cites_of(entry, hd, s) >= {E1, E2}, entry
    assert _count(entry, hd, "Troponin 0.04 ng/mL.") == 1, entry
    assert E2 in _cites_of(entry, hd, "Troponin 0.04 ng/mL.")
    _assert_falsifier_passes(src, entry, hd)


# ---- 3. imaging in the ED note and the radiology report -------------------------------
def test_an_impression_in_the_ed_note_and_the_radiology_report_is_stated_once(hd: mf.Headings) -> None:
    imp = "CT head impression: no acute intracranial abnormality."
    src = _cluster(
        [
            [(C, "Fell from a ladder at home. (Exhibit 1 - p. 43)"), (OTHER, f"{imp} (Exhibit 1 - p. 43)")],
            [(OTHER, f"{imp} (Exhibit 1 - p. 50)")],
        ]
    )
    entry = _merge(src, hd, _pages({1: 60}))
    assert _count(entry, hd, imp) == 1, entry
    assert _cites_of(entry, hd, imp) >= {"(Exhibit 1 - p. 43)", "(Exhibit 1 - p. 50)"}
    assert _count(entry, hd, "Fell from a ladder at home.") == 1
    _assert_falsifier_passes(src, entry, hd)


# ---- 4. polarity ----------------------------------------------------------------------
POLARITY = [
    ("Fracture of the distal radius.", "No fracture of the distal radius."),
    ("Patient discharged home.", "Patient not discharged home."),
    ("Chest pain.", "Denies chest pain."),
    ("Pain 1/10.", "Pain 10/10."),
]


@pytest.mark.parametrize("a,b", POLARITY)
def test_opposite_findings_never_restate_each_other(a: str, b: str) -> None:
    for same_source in (False, True):
        assert not mf.restates(a, b, same_source), (a, b, same_source)
        assert not mf.restates(b, a, same_source), (b, a, same_source)


@pytest.mark.parametrize("a,b", POLARITY)
def test_opposite_findings_both_survive_the_merge(a: str, b: str, hd: mf.Headings) -> None:
    src, pages = _pair(a, b, identical=True)
    entry = _merge(src, hd, pages, force=True)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry


# ---- 5. repeated events -----------------------------------------------------------------
def test_a_dose_given_twice_is_kept_twice_unless_the_pages_are_copies(hd: mf.Headings) -> None:
    s = "Morphine 4 mg IV given."
    assert not mf.restates(s, s, False), "a dose collapses only between identical copies"
    assert mf.restates(s, s, True)
    src, pages = _pair(s, s, identical=False)
    assert _count(_merge(src, hd, pages), hd, s) == 2, "two pages that differ: two administrations"
    src, pages = _pair(s, s, identical=True)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, s) == 1, entry
    assert _cites_of(entry, hd, s) >= {E1, E2}
    _assert_falsifier_passes(src, entry, hd)


# ---- 6. clock times and years ---------------------------------------------------------
@pytest.mark.parametrize(
    "a,b",
    [
        ("BP 120/80 at 03:10.", "BP 120/80 at 05:40."),
        ("Low back pain, onset 2019.", "Low back pain, onset 2021."),
    ],
)
def test_a_differing_clock_time_or_year_keeps_both(a: str, b: str, hd: mf.Headings) -> None:
    for same_source in (False, True):
        assert not mf.restates(a, b, same_source) and not mf.restates(b, a, same_source)
    src, pages = _pair(a, b, identical=True)
    entry = _merge(src, hd, pages, force=True)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry


# ---- 7. tier 2 has no slack -------------------------------------------------------------
A7 = "Assessment: lumbar strain, cervical strain, headache, post-concussive syndrome, follow up with neurology."
B7 = "Assessment: lumbar strain, cervical strain, headache, follow up with orthopedics."


def test_tier_two_needs_every_content_word(hd: mf.Headings) -> None:
    assert not mf.restates(B7, A7, True), "'orthopedics' is not in A: one missing word keeps B"
    src, pages = _pair(A7, B7, identical=True, heading=DX)
    entry = _merge(src, hd, pages, force=True)
    assert _count(entry, hd, A7) == 1 and _count(entry, hd, B7) == 1, entry


def test_tier_two_drops_a_reading_whose_every_word_the_copy_states(hd: mf.Headings) -> None:
    """The positive control for 7, 8 and 9: a subset sentence that is NOT a
    contiguous run of A's tokens drops between identical copies only."""
    a = "Patient reports neck pain and low back pain after the collision."
    b = "Patient reports low back pain."
    assert mf.restates(b, a, True)
    assert not mf.restates(b, a, False), "not contiguous in A: tier 1 keeps it"
    src, pages = _pair(a, b, identical=True)
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, b) == 0 and _count(entry, hd, a) == 1, entry
    assert _cites_of(entry, hd, a) >= {E1, E2}
    _assert_falsifier_passes(src, entry, hd)


# ---- 8. a template page does not unlock tier 2 ----------------------------------------
@pytest.mark.parametrize("repeated", [True, False])
def test_a_page_text_repeated_inside_its_file_is_never_a_copy_partner(repeated: bool, hd: mf.Headings) -> None:
    a = "Patient reports neck pain and low back pain after the collision."
    b = "Patient reports low back pain."
    src = _cluster([[(C, f"{a} (Exhibit 1 - p. 1)")], [(C, f"{b} (Exhibit 2 - p. 1)")]])
    same = {(1, 1): FAX, (2, 1): FAX}
    if repeated:
        same |= {(1, 5): FAX, (2, 4): FAX}
    entry = _merge(src, hd, _pages({1: 10, 2: 10}, same))
    if repeated:
        assert _count(entry, hd, b) == 1, "a fax cover page is not a copy of the visit"
    else:
        assert _count(entry, hd, b) == 0, "control: the same page once per file is a copy"
    assert _count(entry, hd, a) == 1
    _assert_falsifier_passes(src, entry, hd)


# ---- 9. partial page overlap --------------------------------------------------------------
def test_partial_page_overlap_across_exhibits_does_not_unlock_tier_two(hd: mf.Headings) -> None:
    a = "Patient reports neck pain and low back pain after the collision."
    b = "Patient reports low back pain."
    src = _cluster([[(C, f"{a} (Exhibit 1 - p. 42-43)")], [(C, f"{b} (Exhibit 2 - p. 818-819)")]])
    pages = _pages({1: 60, 2: 820}, {(1, 42): ED_PAGE, (2, 818): ED_PAGE})  # p. 819 has no partner
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, b) == 1, entry
    _assert_falsifier_passes(src, entry, hd)


@pytest.mark.parametrize("b_pages,kept", [("44-47", True), ("44-45", False)])
def test_partial_page_overlap_inside_one_exhibit(b_pages: str, kept: bool, hd: mf.Headings) -> None:
    a = "Patient reports neck pain and low back pain after the collision."
    b = "Patient reports low back pain."
    src = _cluster([[(C, f"{a} (Exhibit 1 - p. 42-45)")], [(C, f"{b} (Exhibit 1 - p. {b_pages})")]])
    entry = _merge(src, hd, _pages({1: 60}))
    assert _count(entry, hd, b) == (1 if kept else 0), entry
    assert f"(Exhibit 1 - p. {b_pages})" in entry, "the citation survives either way"
    _assert_falsifier_passes(src, entry, hd)


# ---- 10. laterality ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "a,b", [("Left knee effusion.", "Right knee effusion."), ("Knee effusion.", "Left knee effusion.")]
)
def test_laterality_keeps_both(a: str, b: str, hd: mf.Headings) -> None:
    for same_source in (False, True):
        assert not mf.restates(a, b, same_source) and not mf.restates(b, a, same_source)
    src, pages = _pair(a, b, identical=True)
    entry = _merge(src, hd, pages, force=True)
    assert _count(entry, hd, a) == 1 and _count(entry, hd, b) == 1, entry


# ---- tier 1 shapes ------------------------------------------------------------------------
def test_tier_one_shapes() -> None:
    s = "Neck pain after the collision."
    assert mf.restates(s, s, False), "an identical sentence"
    assert mf.restates("Chest pain after a fall.", "Chest pain after a fall down the stairs.", False), (
        "contained on whole-token boundaries"
    )
    assert not mf.restates("Pain in the arm.", "Pain in the armpit.", False), "never a character substring"
    assert not mf.restates("Pain in the arm.", "Pain in the armpit.", True)
    assert mf.restates(
        "Palpation revealed pain, tenderness and trigger points of the cervical, thoracic and lumbar spines.",
        "Palpation of the cervical, thoracic, and lumbar spines revealed pain, tenderness, and trigger points.",
        False,
    ), "same_fact: only connectives moved"


# ---- 11. a single-fragment visit -------------------------------------------------------
def test_a_single_fragment_visit_collapses_through_the_same_function(hd: mf.Headings) -> None:
    s = "Neck pain after the collision."
    dose = "Ibuprofen 600 mg by mouth given."
    src = _cluster(
        [
            [
                (C, f"{s} (Exhibit 1 - p. 3)"),
                (C, f"{s} (Exhibit 1 - p. 7)"),
                (OTHER, f"{dose} (Exhibit 1 - p. 3)"),
                (OTHER, f"{dose} (Exhibit 1 - p. 8)"),
            ]
        ]
    )
    assert "(1 fragment)" in src
    pages = _pages({1: 12}, {(1, 3): ED_PAGE, (1, 7): ED_PAGE})
    entry = _merge(src, hd, pages)
    assert _count(entry, hd, s) == 1, entry
    assert _cites_of(entry, hd, s) >= {"(Exhibit 1 - p. 3)", "(Exhibit 1 - p. 7)"}
    assert _count(entry, hd, dose) == 2, "pages 3 and 8 differ: the dose stays twice"
    _assert_falsifier_passes(src, entry, hd)


def test_salvage_collapses_too(hd: mf.Headings) -> None:
    """A cluster code will not adjudicate (6 vs 8 of 10) is salvaged with its
    restated sentence still stated once."""
    s = "Chief complaint: chest pain after a fall."
    src = _cluster(
        [
            [(C, f"{s} {E1}"), (C, f"The patient reports neck pain rated 6 of 10. {E1}")],
            [(C, f"{s} {E2}"), (C, f"The patient reports neck pain rated 8 of 10. {E2}")],
        ]
    )
    parsed = mf.parse_clusters(src)[0]
    pages = _pages({1: 60, 2: 820}, {(1, 42): ED_PAGE, (2, 819): ED_PAGE})
    assert merge_stage.merge_cluster(parsed, hd, pages=pages)[0] is None, "still routed"
    entry = merge_stage.salvage_entry(parsed, hd, pages=pages)
    assert _count(entry, hd, s) == 1, entry
    assert _count(entry, hd, "The patient reports neck pain rated 6 of 10.") == 1
    assert _count(entry, hd, "The patient reports neck pain rated 8 of 10.") == 1


# ---- 12. the independent falsifier -------------------------------------------------------
@pytest.mark.parametrize(
    "b,missing",
    [
        ("Neck and shoulder pain after the collision.", "shoulder"),
        ("Neck pain after the collision, rated 7 of 10.", "7"),
    ],
)
def test_the_falsifier_fails_a_drop_whose_fact_the_survivor_lacks(b: str, missing: str, hd: mf.Headings) -> None:
    a = "Neck pain after the collision."
    src = _cluster([[(C, f"{a} {E1}")], [(C, f"{b} {E2}")]])
    bad = f"03/14/2026\nExample Hospital | {C}\n\n{a} {E1} {E2}\n"
    lost = mf.restated_lost(src, bad, hd)
    assert lost and any(missing in line for line in lost), lost
    rc, rep = mf.check(src, bad, hd)
    assert rc != 0 and any(missing in line for line in rep), rep


def test_the_falsifier_passes_a_true_restatement(hd: mf.Headings) -> None:
    a = "Neck pain after the collision."
    src = _cluster([[(C, f"{a} {E1}")], [(C, f"{a} {E2}")]])
    good = f"03/14/2026\nExample Hospital | {C}\n\n{a} {E1} {E2}\n"
    _assert_falsifier_passes(src, good, hd)


# ---- 13. what works today still works ---------------------------------------------------
@pytest.mark.parametrize("with_pages", [False, True])
def test_the_same_citation_exact_duplicate_still_drops(with_pages: bool, hd: mf.Headings) -> None:
    src = _cluster(
        [
            [(C, "Neck pain after the collision. (Exhibit 1 - p. 1)"), (DX, "Cervical strain. (Exhibit 1 - p. 2)")],
            [(DX, "Cervical strain. (Exhibit 1 - p. 2)"), (OTHER, "Physical therapy twice weekly. (Exhibit 1 - p. 2)")],
        ]
    )
    entry = _merge(src, hd, _pages({1: 5}) if with_pages else None)
    assert _count(entry, hd, "Cervical strain.") == 1
    assert _count(entry, hd, "Physical therapy twice weekly.") == 1
    _assert_falsifier_passes(src, entry, hd)


def test_a_conflicting_number_pair_still_routes_to_be_marked(hd: mf.Headings) -> None:
    src, pages = _pair(
        "The patient reports neck pain rated 6 of 10.", "The patient reports neck pain rated 8 of 10.", identical=True
    )
    text, reasons = merge_stage.merge_cluster(mf.parse_clusters(src)[0], hd, pages=pages)
    assert text is None and any("near-duplicate" in r for r in reasons), reasons
