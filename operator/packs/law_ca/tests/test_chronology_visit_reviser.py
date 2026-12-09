"""The visit-facts method's reviser on the made-up matter: its brief is the measured words, it reads the very
chunks the fact reading read, and code keeps only the additions it can verify. Every file, name and date here is
invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common, visit_revise as vr
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from workrunner.api import Done, NeedHelp


#: The reviser's system text as measured (the workspace's copy B, 2026-12-07), word for word.
REVISER_MEASURED = 'You are the REVISER for one medical-chronology entry. You receive: the ENTRY as written (headings and paragraphs), the ROWS list the entry was written from (one fact per row), and some PAGES of the visit\'s record text. Read every line of the PAGES. Find every medical fact printed on those pages that the ENTRY does not state, whether or not it was ever a row: a value, side, time, dose, route, result, a total, a corrected value, an absolute count, a height, a weight, a score, a negative, a tail clause of a sentence, an item of a list, a yes/no clinical field. Values the record itself prints are facts to state as printed, never derived or computed by you. Add each missing fact (and the details a stated fact lacks, as a complete new sentence) as an ADDITION in the entry\'s voice: plain prose, patient\'s words as printed, no em dashes, no ICD codes or charge amounts, no address or phone, no cause or conclusion of your own. Change nothing that is right and never restate a fact the entry already states. Leave out administrative, consent, registration, financial, billing text and content dated to another date of service. Where the scan lost a decimal point or a character so that you cannot tell the value, do not guess: state the value exactly as the page prints it only if the print is plausible as printed; otherwise leave it out. Output ONLY a JSON object: {"additions":[{"heading":"<an existing heading of the entry, spelled exactly>","text":"<the sentence>","file":"<FILE name as in the FILE header>","p":[<page numbers>]}]}. An empty additions list is valid. Every number in a sentence must be printed on one of the pages you cite.\n'
#: The only lines the brief changes: where the measured reviser was handed its inputs and asked for its answer.
REVISER_IO = (
    (
        "You receive: the ENTRY as written (headings and paragraphs), the ROWS list the entry was written from (one fact per row), and some PAGES of the visit's record text.",
        "You receive three files: inputs/entry.txt, the ENTRY as written (headings and paragraphs); inputs/rows.txt, the ROWS list the entry was written from (one fact per row, `R<n>: <fact>`); and inputs/pages.txt, some PAGES of the visit's record text (exactly the pages, in the same chunk of at most 12, that the ROWS were read from: a `[visit ...]` line, then each print under a header `=== FILE: <file name> (fileId <id>) ===`, with page markers `[p.N]`; a scanned page is given as its transcription).",
    ),
    (
        "Output ONLY a JSON object: ",
        "OUTPUT: write one file, {out_dir}/additions.json, and nothing else, with the Write tool, at exactly that full path (never through Bash: cat, echo, tee or a redirect is refused). It holds ONLY a JSON object, no code fence: ",
    ),
)


def test_the_reviser_brief_is_the_measured_words_with_only_its_inputs_and_answer_adapted() -> None:
    brief, measured = common.brief("revise", "v4"), REVISER_MEASURED
    for old, new in REVISER_IO:
        assert measured.count(old) == 1 and brief.count(new) == 1, old
        measured = measured.replace(old, new)
    assert brief == measured
    assert all(f"inputs/{n}" in brief for n in ("entry.txt", "rows.txt", "pages.txt"))
    assert "{out_dir}/" + vr.ANSWER in brief


def test_a_prose_entry_is_not_sent_to_the_reviser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx)
    assert [k for k, _ in ctx.calls if k.startswith("revise:")] == ["revise:v002:0.0", "revise:v003:0.0"]


def test_the_flow_runs_no_page_check_so_a_value_no_page_prints_is_held_by_the_bar_instead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copy B ran no page check after the reviser, and neither does the flow; since 2026-12-08 the bar's measure
    reads every entry it samples against its pages, so a sentence no page prints holds the job there."""
    wrong = {
        **vs.FACTS,
        (vs.ED, 1): [*vs.FACTS[(vs.ED, 1)], {"cat": "vital", "fact": "temperature 103.9", "value": "103.9"}],
    }
    monkeypatch.setattr(vs, "FACTS", wrong)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "measure" and isinstance(outcome, NeedHelp) and outcome.stop_code == "bar_not_met", outcome
    assert "Temperature 103.9." in outcome.tried
    assert not [k for k, _ in ctx.calls if k.startswith("repair:")] and ctx.results["check"]["checked"] == {}


def _proposing(*additions: dict[str, Any]) -> Any:
    """A reviser that proposes `additions` for every chunk whose pages show the page each cites."""

    def answer(kept: dict[str, bytes]) -> dict[str, Any]:
        shown = kept["pages.txt"].decode()
        mine = [a for a in additions if f"=== FILE: {a['file']} " in shown and f"[p.{a['p'][0]}]" in shown]
        return {"additions.json": {"additions": mine}}

    return answer


ICE = {"heading": "Treatment Given", "text": "Ice pack applied to the neck.", "file": vs.ED, "p": [1]}


def test_a_proposed_addition_is_inserted_under_its_heading_cited_to_its_page_by_code(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    vs.measure_passes(ctx)  # ICE is invented: no page of the made-up matter prints it
    ctx.over["revise:"] = _proposing(ICE, dict(ICE))  # proposed twice: inserted once
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    entry = ctx.results["revise"]["entry_texts"]["v001"]
    assert entry.count(f"Ice pack applied to the neck. (FILE: {vs.ED}, p. 1)") == 1
    treatment = entry.split("Treatment Given", 1)[1].split("Recommendations", 1)[0]
    assert treatment.index("Ibuprofen 600 mg") < treatment.index("Ice pack applied"), "after the heading's paragraphs"
    assert ctx.results["revise"]["additions"]["v001"] == {
        "proposed": 2, "dropped_number": 0, "dropped_page": 0, "dropped_heading": 0, "kept": 2, "inserted": 1,
        "empty": 0}  # fmt: skip
    assert "Ice pack applied to the neck." in vs.rows_filed(ctx)[0][2]


def test_an_addition_stating_a_number_its_page_does_not_print_is_dropped_whole(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    wrong = {"heading": "Findings", "text": "Temperature 103.9 with pulse 88.", "file": vs.ED, "p": [1]}
    off = {"heading": "Findings", "text": "Lungs clear.", "file": vs.PT, "p": [1]}  # a page this visit's chunk lacks
    odd = {"heading": "Billing", "text": "Seen in the clinic.", "file": vs.ED, "p": [1]}  # no such heading
    ctx.over["revise:v001"] = {"additions.json": {"additions": [wrong, off, odd, ICE]}}
    vs.measure_passes(ctx)  # ICE is invented: no page of the made-up matter prints it
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    entry = ctx.results["revise"]["entry_texts"]["v001"]
    assert "103.9" not in entry and "Lungs clear" not in entry and "Seen in the clinic" not in entry
    assert "Ice pack applied" in entry
    counts = ctx.results["revise"]["additions"]["v001"]
    assert (counts["dropped_number"], counts["dropped_page"], counts["dropped_heading"], counts["inserted"]) == (
        1,
        1,
        1,
        1,
    )
    assert not [k for k, _ in ctx.calls if k.startswith("revise:v001:0.0:again")], "a drop is never sent back"


def test_an_addition_under_a_menu_heading_the_entry_does_not_have_is_dropped_and_counted(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    dx = {"heading": "Diagnoses", "text": "Cervical sprain.", "file": vs.PT, "p": [1]}  # on the menu, not in v002
    ctx.over["revise:v002"] = _proposing(dx)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    entry = ctx.results["revise"]["entry_texts"]["v002"]
    assert "Diagnoses" not in entry and "Cervical sprain" not in entry
    assert ctx.results["revise"]["additions"]["v002"]["dropped_heading"] == 1


def test_an_addition_cites_every_page_it_names_and_each_number_may_come_from_any_of_them(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    text = "Ice pack applied to the neck before ibuprofen 600 mg."  # 600 is printed on p. 2 only
    both = {"heading": "Treatment Given", "text": text, "file": vs.ED, "p": [1, 2]}
    bare = {**both, "p": 1}  # a page number, not a list: no page cited
    ctx.over["revise:v001"] = {"additions.json": {"additions": [both, bare]}}
    cs.run(ctx)
    entry = ctx.results["revise"]["entry_texts"]["v001"]
    assert entry.count(f"{text} (FILE: {vs.ED}, p. 1-2)") == 1, entry
    assert ctx.results["revise"]["additions"]["v001"]["dropped_page"] == 1


def test_the_reviser_reads_each_chunk_the_facts_run_read_transcribed_pages_too_with_the_entry_and_its_rows(
    tmp_path: Path,
) -> None:
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx)
    assert [k for k, _ in ctx.calls if k.startswith("revise:")] == [
        "revise:v001:0.0",
        "revise:v002:0.0",
        "revise:v003:0.0",
    ]
    shown = ctx.blobs_text("revise:v003:0.0")
    assert shown == ctx.blobs_text("facts:v003:0.0"), "the very chunk the facts run read"
    assert "[p.2]" in shown and "range of motion improved by 10 degrees" in shown, "the transcribed picture is shown"
    assert ctx.blobs_text("revise:v001:0.0", "rows.txt").startswith("R1: ")
    entry, written = ctx.blobs_text("revise:v001:0.0", "entry.txt"), ctx.results["write"]["entry_texts"]["v001"]
    assert "(FILE:" in written and "(FILE:" not in entry, "the entry is read without its citations"
    assert entry.startswith("Chief Complaint & History\n\n") and "Ibuprofen 600 mg" in entry


def test_the_reviser_keeps_the_facts_steps_chunk_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from packs.law_ca.chronology.facts import reading

    whole = reading.chunks
    monkeypatch.setattr(reading, "chunks", lambda packet, most=1: whole(packet, most))  # one page a chunk
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx)
    facts = [k.removeprefix("facts:") for k, _ in ctx.calls if k.startswith("facts:") and k.count(":") == 2]
    revise = [k.removeprefix("revise:") for k, _ in ctx.calls if k.startswith("revise:")]
    assert "v001:0.1" in revise and revise == [k for k in facts if k.split(":")[0] in ("v001", "v002", "v003")]
    for k in revise:
        assert ctx.blobs_text(f"revise:{k}") == ctx.blobs_text(f"facts:{k}"), k


def test_an_unparseable_reviser_answer_runs_once_more(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["revise:v002:0.0:again"] = {"additions.json": {"additions": []}}
    ctx.over["revise:v002:0.0"] = {"additions.json": {"proposals": "none"}}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert "revise:v002:0.0:again" in [k for k, _ in ctx.calls]


# ---------------------------------------------------------------------------
# The number check reads both sides the page check's way, from the chunk
# ---------------------------------------------------------------------------

HD = vr.FW.Headings(tuple(vs.FORM["headings"]))
#: Spellings a page prints (the review's 31): an addition copying one as printed is kept.
SPELLINGS = [
    "BP 142/90", "Pulse 88", "Temp 98.6 F", "WBC 1,200", "Seen 03/04/2025", "Seen 3/4/25", "at 14:30",
    "on 04-Mar-2025", "on March 4, 2025", "pain 6/10", "pain 6 of 10", "ROM 10 degrees", "C5-C6", "L4-5",
    "x2", "2x", "0.5 mg", ".5 mg", "1000 mg", "1,000 mg", "5'10\"", "BMI 27.4", "SpO2 98%", "#3", "T 37.2C",
    "on 4 March 2025", "2 weeks", "two weeks", "ibuprofen 600mg", "Hgb 13.0", "Hgb 13",
]  # fmt: skip


def _judge(text: str, page: str) -> str:
    raw = {"heading": "Findings", "text": text, "file": vs.ED, "p": [1]}
    return vr.judged(raw, {(vs.ED, 1): page}, {"Findings"}, HD)[0]


@pytest.mark.parametrize("printed", SPELLINGS)
def test_an_addition_copying_a_value_as_its_page_prints_it_is_kept(printed: str) -> None:
    assert _judge(f"Recorded {printed}.", f"Nursing note. Recorded {printed}. Patient resting.") == "kept"


def test_a_score_and_a_date_copied_as_printed_are_kept_and_a_number_no_page_prints_drops_the_addition() -> None:
    page = vs.TEXTS[(vs.PT, 1)] + "\nTriage time 04-Mar-2025 14:30."
    assert _judge("Neck pain was 6 of 10.", page) == "kept"
    assert _judge("Triage was recorded on 04-Mar-2025 at 14:30.", page) == "kept"
    assert _judge("Neck pain was 7 of 10.", page) == "dropped_number"
    assert _judge("Neck pain was 6 of 10 at 15:30.", page) == "dropped_number", "one number off drops it whole"


def test_a_shared_page_vouches_only_with_the_lines_the_visits_chunk_showed(tmp_path: Path) -> None:
    other = {"heading": "Treatment Given", "text": "Manual therapy 15 minutes.", "file": vs.PT, "p": [1]}
    ctx = vs.Ctx(tmp_path)
    ctx.over["revise:v002"] = {"additions.json": {"additions": [other]}}  # 15 is printed in v003's half of p. 1
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["revise"]["additions"]["v002"]["dropped_number"] == 1
    assert "Manual therapy 15 minutes" not in ctx.results["revise"]["entry_texts"]["v002"]


def test_an_inserted_additions_page_reaches_the_entrys_source_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vs, "FACTS", {**vs.FACTS, (vs.ED, 2): []})  # the rows cite ED p. 1 only
    ctx = vs.Ctx(tmp_path)
    add = {"heading": "Findings", "text": "Assessment of cervical strain.", "file": vs.ED, "p": [2]}
    ctx.over["revise:v001"] = {"additions.json": {"additions": [add]}}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    ed = next(r for r in vs.rows_filed(ctx) if "Assessment of cervical strain" in r[2])
    assert ed[3].endswith("p. 1-2)"), ed[3]


def test_a_reviser_run_empty_twice_proposes_nothing_and_the_job_goes_on(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["revise:v002:0.0"] = {"additions.json": {"proposals": "none"}}  # and its :again
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["revise"]["additions"]["v002"]["empty"] == 1
    assert ctx.results["revise"]["additions_total"]["empty"] == 1
