"""The collapse wired into the job (plan chron-visit-once, PR 1): page text
reaches the merge from the job's own text files, single-fragment visits are
stated once at assemble, the exhibit rewrite never repeats a citation, the
laterality guard compares ordered pairs, and the $0 rehearsal measures what
the collapse does on a saved job. Names, pages and values are invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobs.medchron import config as config_mod
from jobs.stages import (
    assemble as assemble_stage,
    exhibit_merge as EM,
    merge as merge_stage,
    merge_falsify as mf,
    merge_collapse as MC,
    merge_rehearse,
)
import test_merge_restates as RK
from test_compose_stages import _seed_map, _sr, firm_headings  # noqa: F401 - firm_headings is a pytest fixture

C = "Patient Complaints & Limitations"
OTHER = "All Other Information"
PAGE = "EXAMPLE HOSPITAL EMERGENCY DEPARTMENT. Patient seen after a fall. Morphine given for pain. Plan observe."


@pytest.fixture
def hd(firm_headings: Path) -> mf.Headings:
    return mf.Headings.from_config(config_mod.load(str(firm_headings)))


def _text(pages: list[str]) -> str:
    return "\n".join(f"[p.{i}]\n{t}" for i, t in enumerate(pages, 1))


def _job(slug: Path, unit: str, files: dict[str, list[str]]) -> None:
    """text/<id>.txt, units/<unit>.json and runs/<unit>/exhibit_map.json for
    files named in exhibit order."""
    (slug / "text").mkdir(parents=True, exist_ok=True)
    (slug / "units").mkdir(parents=True, exist_ok=True)
    (slug / "runs" / unit).mkdir(parents=True, exist_ok=True)
    rows, ex = [], {}
    for i, (name, pages) in enumerate(files.items(), 1):
        fid = f"f{i}"
        (slug / "text" / f"{fid}.txt").write_text(_text(pages))
        rows.append({"id": fid, "name": name, "ext": ".pdf"})
        ex[f"{name}.pdf"] = i
    (slug / "units" / f"{unit}.json").write_text(json.dumps(rows))
    (slug / "runs" / unit / "exhibit_map.json").write_text(json.dumps(ex))


def _distinct(n: int) -> list[str]:
    return [f"Invented page {i}: a record line unique to this page and no other." for i in range(1, n + 1)]


DOSE = "Morphine 4 mg IV given."
CLUSTER = (
    "##### CLUSTER 2026-03-14 | examplehospital (2 fragments)\n"
    f"03/14/2026\nExample Hospital | {C}\n\n{DOSE} (Exhibit 1 - p. 2)\n"
    "---FRAGMENT-BREAK---\n"
    f"03/14/2026\nExample Hospital | {C}\n\n{DOSE} (Exhibit 2 - p. 3)\n\n"
)


# ---- laterality as ordered pairs ---------------------------------------------------
def test_laterality_is_compared_as_ordered_pairs(hd: mf.Headings) -> None:
    a, b = "Left effusion, right normal.", "Right effusion, left normal."
    for same_source in (False, True):
        assert not mf.restates(a, b, same_source) and not mf.restates(b, a, same_source)
    assert mf.restates("Left effusion, right normal.", "Left effusion, right normal.", False), "control"
    src = (
        "##### CLUSTER 2026-03-14 | examplehospital (2 fragments)\n"
        f"03/14/2026\nExample Hospital | {C}\n\n{a} (Exhibit 1 - p. 2)\n"
        "---FRAGMENT-BREAK---\n"
        f"03/14/2026\nExample Hospital | {C}\n\n{b} (Exhibit 2 - p. 3)\n\n"
    )
    pages = {1: ["x" * 50, PAGE], 2: ["y" * 50, "z" * 50, PAGE]}
    entry, reasons = merge_stage.merge_cluster(mf.parse_clusters(src)[0], hd, pages=pages)
    assert reasons == [] and entry is not None and a in entry and b in entry, entry


# ---- the stage reads page text from the job ------------------------------------------
@pytest.mark.parametrize("copies", [True, False])
def test_the_merge_stage_finds_copies_from_the_jobs_own_text_files(
    copies: bool, job_dir: Path, firm_headings: Path, data_root: Path
) -> None:
    """A dose collapses only between identical copies, so it can collapse
    here only if the stage read text/<id>.txt through the exhibit map."""
    sr = _sr(job_dir, firm_headings, data_root)
    one = _distinct(3)
    two = _distinct(4)
    one[1] = PAGE
    two[2] = PAGE if copies else PAGE + " Second dose charted."
    _job(sr.slug_dir, "alpha", {"ed note": one, "ed note copy": two})
    d = sr.slug_dir / "runs" / "alpha"
    (d / "clusters.md").write_text(CLUSTER)
    assert merge_stage.run(sr) == 0
    merged = (d / "merged.md").read_text()
    assert merged.count(DOSE) == (1 if copies else 2), merged
    assert "(Exhibit 1 - p. 2)" in merged and "(Exhibit 2 - p. 3)" in merged


def test_page_texts_maps_each_file_through_the_exhibit_map(tmp_path: Path) -> None:
    _job(tmp_path, "alpha", {"b record": ["one " * 20, "two " * 20], "a record": ["three " * 20]})
    pages = merge_stage.page_texts(tmp_path, "alpha")
    assert sorted(pages) == [1, 2] and len(pages[1]) == 2 and pages[2][0].startswith("three")


# ---- a single-fragment visit is stated once at assemble ---------------------------------
SINGLE = """## ENTRIES
01/02/2026
Example Clinic | Patient Complaints & Limitations

Neck pain after the collision. (FILE: clinic note.pdf, p. 1)

Neck pain after the collision. (FILE: clinic note.pdf, p. 2)

01/09/2026
Example Imaging | Medical Diagnoses

MRI of the cervical spine shows a disc bulge at C5-6. (FILE: mri report.pdf, p. 1, p. 3)

## FILES-SEEN
=== FILE: clinic note.pdf (fileId clinic_note) === entries: 1
=== FILE: mri report.pdf (fileId mri_report) === entries: 1
"""


@pytest.mark.parametrize("reprint", [True, False])
def test_assemble_states_a_single_fragment_visit_once(
    reprint: bool, job_dir: Path, firm_headings: Path, data_root: Path
) -> None:
    """One window citing two pages: one statement when the pages read the same
    (a reprint), two events when they differ (2026-12-02 review, issue 5)."""
    sr = _sr(job_dir, firm_headings, data_root)
    d = _seed_map(sr, text=SINGLE, usage=[{"chunk": 1, "stop": "end_turn"}])
    (sr.slug_dir / "text").mkdir(exist_ok=True)
    (sr.slug_dir / "text" / "a.txt").write_text(_text([PAGE, PAGE if reprint else _distinct(2)[1]]))
    assert assemble_stage.run(sr) == 0
    entries = (d / "entries.md").read_text()
    if not reprint:
        assert entries.count("Neck pain after the collision.") == 2, entries
        return
    assert entries.count("Neck pain after the collision.") == 1, entries
    assert "Neck pain after the collision. (Exhibit 1 - p. 1) (Exhibit 1 - p. 2)" in entries, entries
    # an entry with nothing restated is written exactly as the map wrote it
    assert (
        "01/09/2026\nExample Imaging | Medical Diagnoses\n\n"
        "MRI of the cervical spine shows a disc bulge at C5-6. (Exhibit 2 - p. 1, 3)"
    ) in entries


# ---- the exhibit rewrite never repeats a citation ----------------------------------------
def test_the_exhibit_rewrite_collapses_a_citation_it_made_repeat() -> None:
    plan = EM.Plan([EM.Merge(kept=1, dropped=2, pages=[5])])
    text = "Chest pain after a fall. (Exhibit 1 - p. 5) (Exhibit 2 - p. 1)\n\nPlan observe. (Exhibit 3 - p. 2)"
    out, misses = EM.rewrite(text, plan, plan.page)
    assert misses == []
    assert out == "Chest pain after a fall. (Exhibit 1 - p. 5)\n\nPlan observe. (Exhibit 2 - p. 2)", out


# ---- the $0 rehearsal --------------------------------------------------------------------
def _saved_job(tmp: Path, *, with_text: bool = True) -> Path:
    slug = tmp / "job" / "data" / "example-matter"
    one, two = _distinct(3), _distinct(4)
    one[1] = two[2] = PAGE
    one[0] = one[2] = "EXAMPLE CLINIC NOTE, printed twice in the file. Neck pain after the collision. Plan rest."
    _job(slug, "alpha", {"ed note": one, "ed note copy": two})
    if not with_text:
        (slug / "text" / "f2.txt").unlink()
    d = slug / "runs" / "alpha"
    (d / "clusters.md").write_text(CLUSTER)
    old = f"03/14/2026\nExample Hospital | {C}\n\n{DOSE} (Exhibit 1 - p. 2)\n\n{DOSE} (Exhibit 2 - p. 3)\n"
    (d / "merged.md").write_text(old)
    (d / "entries.md").write_text(
        f"03/20/2026\nExample Clinic | {C}\n\nNeck pain after the collision. (Exhibit 1 - p. 1)\n\n"
        "Neck pain after the collision. (Exhibit 1 - p. 3)\n\n"
    )
    return tmp / "job"


def test_the_rehearsal_measures_the_collapse_on_a_saved_job(tmp_path: Path, firm_headings: Path) -> None:
    job = _saved_job(tmp_path)
    rc, lines = merge_rehearse.rehearse(job, config=str(firm_headings))
    text = "\n".join(lines)
    assert rc == 0, text
    assert "cited pages resolved to text: 4 of 4 (100.0%)" in text
    before = next(ln for ln in lines if ln.startswith("restated share before"))
    after = next(ln for ln in lines if ln.startswith("restated share after"))
    assert "(10 of 20 words)" in before and "(0 of 10 words)" in after, (before, after)
    assert "copy 1" in text and "equal 1" in text
    assert "merge falsifier: PASS" in text
    drops = (job / "collapse-rehearsal-drops.md").read_text()
    assert "DROPPED: Morphine 4 mg IV given." in drops and "DROPPED: Neck pain after the collision." in drops


def test_the_rehearsal_refuses_when_a_cited_page_has_no_text(tmp_path: Path, firm_headings: Path) -> None:
    rc, lines = merge_rehearse.rehearse(_saved_job(tmp_path, with_text=False), config=str(firm_headings))
    assert rc == 1 and lines[0].startswith("cited pages resolved to text: 3 of 4"), lines
    assert any("Exhibit 2 p. 3" in ln for ln in lines) and lines[-1].startswith("REFUSED")


def test_the_rehearsal_is_reachable_from_the_merge_module(
    tmp_path: Path, firm_headings: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`merge.rehearse(job_dir)` and the CLI's `main` read the firm config the
    seat names (MEDCHRON_FIRM_CONFIG) when none is passed."""
    monkeypatch.setenv(config_mod.ENV_PATH, str(firm_headings))
    job = _saved_job(tmp_path)
    assert any(ln.startswith("restated share after") for ln in merge_stage.rehearse(job))
    assert merge_rehearse.main([str(job), "--out", str(tmp_path / "drops.md")]) == 0
    assert "resolved to text: 4 of 4" in capsys.readouterr().out and (tmp_path / "drops.md").is_file()


def test_a_lost_restated_fact_has_its_own_exit_and_reason(hd: mf.Headings) -> None:
    from jobs.medchron import dag

    """A sentence dropped from a paragraph that survives leaves the paragraph
    count whole (check 4 passes); only the sentence check sees the loss."""
    src = CLUSTER.replace(f"{DOSE} (Exhibit 2 - p. 3)", f"{DOSE} Shoulder pain noted. (Exhibit 2 - p. 3)")
    bad = f"03/14/2026\nExample Hospital | {C}\n\n{DOSE} (Exhibit 1 - p. 2)\n\n{DOSE} (Exhibit 2 - p. 3)\n"
    rc, rep = mf.check(src, bad, hd)
    assert rc == 6 and any("shoulder" in ln for ln in rep), rep
    exits = next(s for s in dag.STAGES if s.name == "merge").exit_map
    assert exits[6][1].startswith("merge_lost_fact: "), exits[6]
    assert [exits[k][1].split(":")[0] for k in (3, 4, 5)] == [
        "merge_lost_citation",
        "merge_lost_paragraph",
        "merge_lost_entry",
    ]


# ---- 2026-12-02 review: five wrong collapses, each reproduced, each kept ------------------
@pytest.mark.parametrize(
    "a,b",
    [
        ("Denies neck pain, reports headache.", "Reports neck pain, denies headache."),
        ("Patient rear-ended the other driver.", "The other driver rear-ended the patient."),
        (
            "X-ray of the cervical spine and MRI of the lumbar spine.",
            "X-ray of the lumbar spine and MRI of the cervical spine.",
        ),
    ],
)
def test_a_word_order_swap_across_sources_keeps_both(a: str, b: str, hd: mf.Headings) -> None:
    """Issue 1: the same words in another order is another fact; only one
    citation (a reword in place) may collapse a reordering."""
    assert mf.restates_tier(b, a, False, across=True) is None
    src = RK._cluster([[(C, f"{a} {RK.E1}")], [(C, f"{b} {RK.E2}")]])
    entry = RK._merge(src, hd, None)
    assert RK._count(entry, hd, a) == 1 and RK._count(entry, hd, b) == 1, entry
    bad = f"03/14/2026\nExample Hospital | {C}\n\n{a} {RK.E1} {RK.E2}\n"
    assert any("word order" in ln for ln in mf.restated_lost(src, bad, hd)), "the falsifier catches the swap"


@pytest.mark.parametrize(
    "a",
    [
        "Rib fracture unlikely on CT.",
        "Rib fracture excluded.",
        "Rib fracture considered.",
        "Concern for rib fracture.",
        "Rib fracture questionable.",
        "Rib fracture doubtful.",
        "Contusion versus rib fracture.",
        "Differential includes rib fracture.",
        "Query rib fracture.",
        "Differential Dx. Rib fracture.",
    ],
)
@pytest.mark.parametrize("identical", [False, True])
def test_a_hedged_survivor_never_absorbs_a_plain_finding(a: str, identical: bool, hd: mf.Headings) -> None:
    """Issue 2: "Rib fracture." is not stated by a sentence that doubts it."""
    src, pages = RK._pair(a, "Rib fracture.", identical=identical)
    entry = RK._merge(src, hd, pages)
    assert f"Rib fracture. {RK.E2}" in entry.splitlines(), entry


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Discharge plan reviewed with patient and spouse.", "Discharge plan reviewed with patient or spouse."),
        ("Discharge plan reviewed with patient or spouse.", "Discharge plan reviewed with patient and spouse."),
        ("Ice or heat to the neck as needed.", "Ice and heat to the neck as needed."),
        ("Ice or heat to the neck as needed.", "Ice to the neck as needed."),
        ("Ice to the neck as needed.", "Ice and heat to the neck as needed."),
        ("Neither nausea nor dizziness reported.", "Nausea and dizziness reported."),
        ("Exercises taught with brace.", "Exercises taught without brace."),
    ],
)
@pytest.mark.parametrize("identical", [False, True])
def test_a_changed_connective_is_never_a_restatement(a: str, b: str, identical: bool, hd: mf.Headings) -> None:
    """Rehearsal 3: a copy-tier drop lost "or" where the survivor said "and".
    `b` is never dropped (a shorter list may still drop onto it)."""
    src, pages = RK._pair(a, b, identical=identical)
    entry = RK._merge(src, hd, pages)
    assert any(line.startswith(f"{b} ") and RK.E2 in line for line in entry.splitlines()), entry


def test_two_records_that_differ_still_route_before_any_collapse(hd: mf.Headings) -> None:
    """Issue 3: the near-duplicate check reads the paragraphs as the windows
    wrote them, so a collapse of their shared sentence cannot hide that the
    vitals differ."""
    tail = " Patient reports neck pain after the collision with headache, dizziness and nausea since the crash."
    src = RK._cluster(
        [[(C, f"Vitals BP 120/80, pulse 72.{tail} {RK.E1}")], [(C, f"Vitals BP 130/85, pulse 72.{tail} {RK.E2}")]]
    )
    text, reasons = merge_stage.merge_cluster(mf.parse_clusters(src)[0], hd)
    assert text is None and any("near-duplicate" in r for r in reasons), reasons


def test_the_copy_test_reads_each_sentences_own_pages(hd: mf.Headings) -> None:
    """Issue 4: a paragraph citing the copied page (p. 2) and another (p. 9)
    makes its p. 9 dose no copy of the other exhibit's p. 3 dose."""
    pages = RK._pages({1: 12, 2: 5}, {(1, 2): RK.ED_PAGE, (2, 3): RK.ED_PAGE})
    src = RK._cluster(
        [
            [(C, f"Patient seen in ED. (Exhibit 1 - p. 2) {DOSE} (Exhibit 1 - p. 9)")],
            [(C, f"{DOSE} (Exhibit 2 - p. 3)")],
        ]
    )
    entry = RK._merge(src, hd, pages)
    assert RK._count(entry, hd, DOSE) == 2, entry


def test_one_window_stating_an_event_on_two_pages_keeps_both(hd: mf.Headings) -> None:
    """Issue 5: one writer, two different pages: two events."""
    s = (
        f"01/02/2026\nExample Clinic | {C}\n\nPatient vomited. (Exhibit 1 - p. 3)\n\n"
        "Ondansetron given. (Exhibit 1 - p. 3)\n\nPatient vomited. (Exhibit 1 - p. 7)\n\n"
        "Ondansetron given. (Exhibit 1 - p. 7)\n"
    )
    for sigs in ({}, MC.page_sigs(RK._pages({1: 10}))):
        out, col = merge_stage.collapse_single(s, "2026-01-02", "exampleclinic", hd, sigs)
        assert out == s and col.drops == [], out


# ---- the word order holds the code's drops, never the model's wording ---------------------
REORDER_SRC = RK._cluster(
    [
        [(C, f"Neck pain rated 6 of 10 after the collision. {RK.E1}")],
        [(C, f"Neck pain rated 8 of 10 after the collision. {RK.E2}")],
    ]
)
REORDERED = (
    f"03/14/2026\nExample Hospital | {C}\n\nAfter the collision, neck pain rated 6 of 10. {RK.E1}\n\n"
    f"Neck pain rated 8 of 10 after the collision. {RK.E2}\n"
)


def test_reordered_wording_is_refused_from_the_code_and_passed_from_the_model(hd: mf.Headings) -> None:
    rc, rep = mf.check(REORDER_SRC, REORDERED, hd)
    assert rc == 6 and any("word order" in ln for ln in rep), "a code drop must keep the sentence's order"
    rc, rep = mf.check(REORDER_SRC, REORDERED, hd, code=())
    assert rc == 0, rep


def test_the_merge_stage_holds_a_model_merged_cluster_only_to_the_checks_it_had(
    job_dir: Path, firm_headings: Path, data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cluster routes (6 vs 8 of 10); the model returns it with one
    sentence's words reordered; the stage passes it."""
    sr = _sr(job_dir, firm_headings, data_root)
    d = sr.slug_dir / "runs" / sr.unit.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "clusters.md").write_text(REORDER_SRC)
    monkeypatch.setattr(merge_stage.merge_model, "merge_blocks", lambda *_a: [REORDERED])
    assert merge_stage.run(sr) == 0
    assert json.loads((d / "merge_route.json").read_text())["routed"], "the cluster went to the model"
    assert "After the collision, neck pain rated 6 of 10." in (d / "merged.md").read_text()


# ---- the $0 rehearsal's shapes (2026-12-02): routed clusters, form lines, layout ----------
CC = "Chief complaint: chest pain after a fall."
ROUTED_SRC = RK._cluster(
    [
        [(C, f"{CC} (Exhibit 1 - p. 2)"), (C, "Head CT findings:\nNo acute bleed. (Exhibit 1 - p. 2)")],
        [(C, f"{CC} (Exhibit 2 - p. 3)")],
    ]
)
MODEL_ENTRY = (
    f"03/14/2026\nExample Hospital | {C}\n\n{CC} (Exhibit 1 - p. 2)\n\n"
    f"Head CT findings:\nNo acute bleed. (Exhibit 1 - p. 2)\n\n{CC} (Exhibit 2 - p. 3)\n"
)


def test_a_routed_cluster_is_collapsed_after_the_model_merges_it(
    job_dir: Path, firm_headings: Path, data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cluster routes (a list lead-in reads as an unknown heading); the
    model's entry states the complaint twice; the same collapse states it
    once, keeps the list as written, and records that it ran."""
    sr = _sr(job_dir, firm_headings, data_root)
    d = sr.slug_dir / "runs" / sr.unit.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "clusters.md").write_text(ROUTED_SRC)
    monkeypatch.setattr(merge_stage.merge_model, "merge_blocks", lambda *_a: [MODEL_ENTRY])
    assert merge_stage.run(sr) == 0
    assert json.loads((d / "merge_route.json").read_text())["routed"], "the cluster went to the model"
    merged = (d / "merged.md").read_text()
    assert merged.count(CC) == 1, merged
    assert f"{CC} (Exhibit 1 - p. 2) (Exhibit 2 - p. 3)" in merged
    assert "Head CT findings:\nNo acute bleed. (Exhibit 1 - p. 2)" in merged, "the list keeps its lines"
    rec = json.loads((d / "collapse.json").read_text())
    assert rec["ran"] is True and rec["drops"] == 1 and rec["words_after"] < rec["words_before"], rec
    post = rec["parts"]["merge_model"]
    assert post["drops"] == 1 and post["words_after"] < post["words_before"], "the post-model pass wrote its part"
    assert "merge" not in rec["parts"], "no cluster was merged in code: the pre-routing pass leaves no part"


def test_no_collapse_record_where_the_collapse_did_not_run(job_dir: Path, firm_headings: Path, data_root: Path) -> None:
    """No clusters: the merge's collapse never ran, so no record claims it did."""
    sr = _sr(job_dir, firm_headings, data_root)
    d = sr.slug_dir / "runs" / sr.unit.unit
    d.mkdir(parents=True, exist_ok=True)
    (d / "clusters.md").write_text("")
    assert merge_stage.run(sr) == 0
    assert not (d / "collapse.json").exists()


@pytest.mark.parametrize("copies", [False, True])
def test_two_lines_of_one_form_with_one_citation_are_never_collapsed(copies: bool, hd: mf.Headings) -> None:
    """Per-domain questionnaire scores on one page read alike: each is its own
    line of the form, never a restatement of another."""
    s = (
        f"01/02/2026\nExample Clinic | {C}\n\nMobility. Domain score 4. (Exhibit 1 - p. 5)\n\n"
        "Self-care. Domain score 4. (Exhibit 1 - p. 5)\n"
    )
    sigs = MC.page_sigs(RK._pages({1: 6})) if copies else {}
    out, col = merge_stage.collapse_single(s, "2026-01-02", "exampleclinic", hd, sigs)
    assert out == s and col.drops == [], out
    src = RK._cluster(
        [[(C, "Mobility. Domain score 4. (Exhibit 1 - p. 5)")], [(C, "Self-care. Domain score 4. (Exhibit 1 - p. 5)")]]
    )
    entry = RK._merge(src, hd, RK._pages({1: 6}))
    assert entry.count("Domain score 4.") == 2, entry


def test_a_collapsed_entry_keeps_its_lines_and_paragraphs(hd: mf.Headings) -> None:
    """A drop removes its sentence and citation only: a table's lines stay
    lines, every untouched paragraph reads exactly as written."""
    table = "Questionnaire by domain.\nMobility 4 of 5.\nSelf-care 3 of 5. (Exhibit 1 - p. 2)"
    s = (
        f"01/02/2026\nExample Clinic | {C}\n\nNeck pain after the collision. (Exhibit 1 - p. 1)\n\n"
        f"{table}\n\nNeck pain after the collision. (Exhibit 1 - p. 3)\n"
    )
    sigs = MC.page_sigs(RK._pages({1: 4}, {(1, 1): RK.ED_PAGE, (1, 3): RK.ED_PAGE}))
    out, col = merge_stage.collapse_single(s, "2026-01-02", "exampleclinic", hd, sigs)
    assert len(col.drops) == 1, out
    assert out == (
        f"01/02/2026\nExample Clinic | {C}\n\n"
        "Neck pain after the collision. (Exhibit 1 - p. 1) (Exhibit 1 - p. 3)\n\n"
        f"{table}\n"
    ), out
