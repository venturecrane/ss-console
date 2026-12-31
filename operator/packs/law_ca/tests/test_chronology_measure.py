"""The bar every chronology meets, measured by the job before it files (packs/law_ca/chronology/measure.py).

On the made-up three-visit matter (visit_support): two stand-in readers that read the pages correctly, and
tests that change one reader's answer to show what code does with it. Every name, date and value is invented.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common, entry_parts as EP, measure, measure_match as MM, measure_read as MR
from packs.law_ca.chronology.facts import write as FW
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from document_deliverables.runs.api import Done, NeedHelp

NOTES = "Medical Chronology - Review Notes.docx"
#: A fact the ED's first page prints that no entry states: a correct reader of that page finds it missing.
NUMB = {"fact": "left arm numbness", "file": vs.ED, "p": 1}
NUMB_LINE = {"heading": "Findings", "text": "Left arm numbness.", "file": vs.ED, "p": [1]}


class Ctx(vs.Ctx):
    """The made-up matter, its measure readers' answers passed through ``change(key, answer)``."""

    def __init__(self, tmp: Path, change: Any = None, **over: Any) -> None:
        super().__init__(tmp, **over)
        self.change = change or (lambda _key, answer: answer)
        self.last_kept: dict[str, bytes] = {}

    def _made(self, call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        if call_key.startswith("measure:") and not any(call_key.startswith(p) for p in self.over):
            self.last_kept = kept
            return {"measure.json": self.change(call_key, cs.measure_answer(kept, vs.facts_answer))}
        return super()._made(call_key, kept)


def _numb(reading: str = "", readers: str = "ab") -> Any:
    """Both readers (or only ``readers``) of the ED's first page find NUMB missing, in ``reading`` or every one."""

    def change(key: str, answer: dict[str, Any]) -> dict[str, Any]:
        _, rd, vid, _chunk, reader = key.split(":")[:5]
        if vid == "v001" and reader in readers and (not reading or rd == reading):
            return {**answer, "missing": [*answer["missing"], dict(NUMB)]}
        return answer

    return change


def _measures(ctx: Ctx) -> list[str]:
    return [k for k, _ in ctx.calls if k.startswith("measure:")]


def _notes(ctx: Ctx) -> str:
    return cs.text_of(cs.filed(ctx, NOTES))


# -- a chronology at the bar files, and the notes say every count as found ----------------------------------


def test_a_chronology_at_the_bar_files_with_every_count_in_the_result_and_the_notes(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    bar = ctx.results["measure"]["bar"]
    assert bar["met"] is True and bar["basis"] == "whole" and len(bar["readings"]) == 1 and not bar["checked_by_smd"]
    first = bar["readings"][0]
    assert (first["visits"], first["missing"], first["wrong"], first["control"]) == (3, 0, 0, "caught")
    assert first["rows"] == sum(len(r) for r in json.loads(ctx.kept(ctx.results["merge"]["rows"])).values())
    assert ctx.results["file"]["bar"] == bar
    notes = _notes(ctx)
    assert f"Reading 1: 3 visits, {first['pages']} pages, {first['rows']} facts; 0 facts missing" in notes
    assert "the chronology met the standard" in notes
    keys = _measures(ctx)
    assert {k.rsplit(":", 1)[1] for k in keys} == {"a", "b"} and len(keys) % 2 == 0
    assert all(c == common.MEASURE_CEILING_MICROS for k, c in ctx.calls if k.startswith("measure:"))


def test_the_readers_get_the_entry_numbered_by_code_one_in_reverse_and_the_control_left_out(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    cs.run(ctx)
    given = {k: ctx.blobs_text(k, "entry.txt") for k in _measures(ctx)}
    for k in (k for k in given if k.endswith(":a")):
        ours, theirs = given[k].splitlines(), given[k[:-1] + "b"].splitlines()
        assert ours == list(reversed(theirs)) and ours[0].startswith("S1: ")
    hd = measure.FW.Headings(tuple(ctx.results["revise"]["form"]["headings"]))
    every = {s for t in ctx.results["check"]["entry_texts"].values() for s in MR.split(EP.parse(t, hd))[0]}
    shown = {line.split(": ", 1)[1] for t in given.values() for line in t.splitlines()}
    [planted] = every - shown
    assert len(MM.numbers(planted)) == 1, "the control states exactly one value"


# -- code's arithmetic -------------------------------------------------------------------------------------


def test_a_miss_counts_only_when_both_readers_find_it(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, _numb(readers="a"))
    step, outcome = cs.run(ctx)
    assert step == "file" and ctx.results["measure"]["bar"]["readings"][0]["missing"] == 0, outcome


def test_two_phrases_for_one_fact_match_by_page_values_then_words() -> None:
    assert MM.same_fact("BP 142/90", "blood pressure 142/90")
    assert not MM.same_fact("BP 142/90", "BP 142/88"), "another value is another fact"
    assert MM.same_fact("ibuprofen 600 mg", "Ibuprofen 600mg prescribed.")
    assert MM.same_fact("shortness of breath", "SOB reported")
    assert not MM.same_fact("lumbar MRI ordered", "cervical X-ray ordered")
    a = [{"fact": "BP 142/90", "file": "f.pdf", "p": 1}]
    assert MM.matched(a, [{"fact": "blood pressure 142/90", "file": "f.pdf", "p": 2}]) == [], "another page"


def _visit(sentences: list[str], rows: int) -> MR.Visit:
    v = MR.Visit("v9", rows, sentences, [{("f.pdf", 1)} for _ in sentences], ["x", "y"])
    MR.entry_input(v, "a")
    return v


def _answer(missing: list[str], supported: list[int]) -> dict[str, Any]:
    return {"missing": [{"fact": f, "file": "f.pdf", "p": 1} for f in missing],
            "supported": [{"s": n, "file": "f.pdf", "p": 1} for n in supported]}  # fmt: skip


def test_the_base_is_codes_rows_and_a_sentence_is_wrong_only_when_neither_reader_supports_it() -> None:
    v = _visit(["One.", "Two.", "Three."], rows=40)
    answers = {"v9": {"a": [_answer([f"fact {n}" for n in range(30)] + ["pulse 88"], [2]), _answer([], [])],
                      "b": [_answer(["pulse 88"], []), _answer([], [3])]}}  # fmt: skip
    got = MR.tally([v], answers, MR.Count())
    assert got.rows == 40, "a reader listing more never changes the base"
    assert [m["fact"] for m in got.missed] == ["pulse 88"]
    assert [w["sentence"] for w in got.wrong] == ["One."], "S2 a supported it; S3 b did, in another chunk"


def test_the_control_is_a_sentence_of_one_value_stated_nowhere_else_in_its_entry() -> None:
    page = "=== FILE: f.pdf (fileId f.pdf) ===\n[p.1]\nBP 142/90. Pulse 88. Weight 184 lbs."
    sents = ["BP 142/90, pulse 88.", "Weight 184 lbs.", "Pulse 88 again."]
    for seed in range(20):
        v = MR.Visit("v9", 3, sents, [{("f.pdf", 1)}] * 3, [page])
        assert MR.plant([v], random.Random(seed)) is v and v.sentences[v.planted] == "Weight 184 lbs.", seed


def test_a_repaired_entrys_new_pages_join_its_cites_and_its_row_is_rebuilt() -> None:
    form = {"columns": ["Date", "Provider", "Summary", "Source"], "date_column": 0, "provider_column": 1,
            "summary_column": 2}  # fmt: skip
    entry = {
        "id": "v1",
        "date": "2025-03-04",
        "provider": "Clinic",
        "cites": [{"file": "f.pdf", "page": 1}],
        "facts": [],
    }
    checked = {"entry_texts": {"v1": "old"}, "entries": [entry], "rows": [{"entries": ["v1"], "cells": ["x"] * 4}]}
    text = "03/04/2025\nClinic | Findings\n\nNew fact."
    parts = {"v1": EP.parse(text, FW.Headings(("Findings",)))}
    out = measure.rebuilt(checked, form, {"v1": text}, {"v1": [("f.pdf", 2)]}, parts)
    assert out["entries"][0]["cites"] == [{"file": "f.pdf", "page": 1}, {"file": "f.pdf", "page": 2}]
    assert "New fact." in out["rows"][0]["cells"][2] and checked["entries"][0]["cites"] == [
        {"file": "f.pdf", "page": 1}
    ]


# -- the sample ----------------------------------------------------------------------------------------------


def test_the_draw_is_seeded_weighted_to_the_longest_visits_and_disjoint_when_asked() -> None:
    pages = {f"v{n:03d}": n for n in range(1, 31)}
    one = MR.order(pages, random.Random(7))
    assert one == MR.order(pages, random.Random(7)), "seeded: a resumed job draws the same visits"
    first4 = [pages[v] for s in range(200) for v in MR.order(pages, random.Random(s))[:4]]
    assert sum(first4) / len(first4) > 18, "weighted to the longest visits (an even draw averages 15.5 pages)"
    task = {"pages": pages}
    texts = dict.fromkeys(pages, "x")
    assert not set(MR.visits_for(task, texts, 400, random.Random(1), {"v030", "v029"})) & {"v030", "v029"}


def test_a_visit_longer_than_its_share_is_taken_by_a_run_of_whole_chunks_and_named_partial() -> None:
    chunks = [(f"c{n}", 12) for n in range(8)]  # 96 pages
    taken, partial = MR.chunks_taken(chunks, MR.VISIT_PAGES, random.Random(3))
    assert partial and len(taken) * 12 <= MR.VISIT_PAGES and taken
    names = [t for t, _ in chunks]
    start = names.index(taken[0])
    assert taken == names[start : start + len(taken)], "consecutive whole chunks"
    assert MR.chunks_taken(chunks[:2], MR.VISIT_PAGES, random.Random(3)) == (["c0", "c1"], False)


def test_a_visit_too_large_to_show_whole_keeps_exactly_the_rows_citing_a_page_taken() -> None:
    """A Row's cites are (file id, file name, page): a partial visit keeps the rows citing a page the readers
    see, matched on file name and page (2026-12-09: the 2-part unpacking failed every visit over 48 pages)."""
    from packs.law_ca.chronology.facts.rows import Row

    pages = 60  # five chunks of twelve: over VISIT_PAGES, so the visit is partial
    packet = "=== FILE: chart.pdf (fileId F1) ===\n" + "\n".join(f"[p.{n}] note {n}" for n in range(1, pages + 1))
    rows = [Row(f"r{n}", "dx", f"fact {n}", False, (("F1", "chart.pdf", n),)) for n in range(1, pages + 1)]
    rows.append(Row("other", "dx", "elsewhere", False, (("F2", "other.pdf", 1),)))
    hd = measure.FW.Headings(())
    v = MR.take_visit("v1", {"v1": "01/02/2026\nClinic"}, rows, [packet], hd, 0, random.Random(5))
    assert v.partial and 0 < len(v.pages()) <= MR.VISIT_PAGES
    kept = {r.id for r in rows if any((f, p) in v.pages() for _i, f, p in r.cites)}
    assert v.rows == len(kept) == len(v.pages()), "exactly the rows citing a taken page"


def test_the_round_seed_comes_from_the_tasks_own_rows() -> None:
    merged = {"rows": {"sha256": "ab" * 32}}
    assert MR.seed(merged, "1") == MR.seed(merged, "1") != MR.seed(merged, "2")
    assert MR.seed(merged, "1") != MR.seed({"rows": {"sha256": "cd" * 32}}, "1")


# -- the control, and what a reader's empty answer does ----------------------------------------------------


def _blind_b(key: str, answer: dict[str, Any]) -> dict[str, Any]:
    return {**answer, "missing": []} if key.endswith(":b") else answer


def test_a_control_a_reader_does_not_catch_voids_the_measure_never_a_pass(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, _blind_b)
    step, outcome = cs.run(ctx)
    assert step == "measure" and isinstance(outcome, NeedHelp) and outcome.stop_code == measure.VOID, outcome
    assert "planted sentence" in outcome.tried and not ctx.effects, "nothing filed"


def _planted_vid(tmp: Path) -> str:
    tmp.mkdir()
    ctx = Ctx(tmp)
    cs.run(ctx)
    hd = measure.FW.Headings(tuple(ctx.results["revise"]["form"]["headings"]))
    for vid, text in ctx.results["check"]["entry_texts"].items():
        shown = {line.split(": ", 1)[1] for k in _measures(ctx) if f":{vid}:" in k
                 for line in ctx.blobs_text(k, "entry.txt").splitlines()}  # fmt: skip
        if set(MR.split(EP.parse(text, hd))[0]) - shown:
            return vid
    raise AssertionError("no control")


def test_an_empty_answer_twice_drops_that_visit_not_the_measure(tmp_path: Path) -> None:
    planted = _planted_vid(tmp_path / "first")
    other = next(v for v in ("v001", "v002", "v003") if v != planted)
    (tmp_path / "second").mkdir()
    ctx = Ctx(tmp_path / "second")
    ctx.over[f"measure:1:{other}:0:a"] = {"measure.json": {"missing": "none"}}
    step, outcome = cs.run(ctx)
    assert step == "file", outcome
    first = ctx.results["measure"]["bar"]["readings"][0]
    assert (first["dropped"], first["visits"]) == (1, 2) and f"measure:1:{other}:0:a:again" in _measures(ctx)
    (tmp_path / "third").mkdir()
    ctx = Ctx(tmp_path / "third")
    ctx.over[f"measure:1:{planted}:0:a"] = {"measure.json": {"missing": "none"}}
    step, outcome = cs.run(ctx)
    assert step == "measure" and outcome.stop_code == measure.VOID and "control's visit" in outcome.tried


# -- not met: the repair, then the rule's judgement --------------------------------------------------------


def _fixed_in_reading_2(first: Any) -> Any:
    def change(key: str, answer: dict[str, Any]) -> dict[str, Any]:
        if key.startswith("measure:2:v001:"):  # the page prints the numbness; the stand-in's text of it does not
            return _all_supported(answer, key)
        return first(key, answer)

    return change


def _all_supported(answer: dict[str, Any], _key: str) -> dict[str, Any]:
    return {**answer, "supported": [*answer["supported"], *({"s": n, "file": vs.ED, "p": 1} for n in range(1, 40))]}


def test_a_small_task_repairs_every_confirmed_miss_and_reads_exactly_those_visits_again(tmp_path: Path) -> None:
    """Read whole (under 400 rows): no rate decides; MET when the re-read finds nothing left."""
    ctx = Ctx(tmp_path, _fixed_in_reading_2(_numb(reading="1")))
    ctx.over["revise:bar:v001"] = {"additions.json": {"additions": [NUMB_LINE]}}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    missed = ctx.blobs_text("revise:bar:v001:0.0", "missed.txt")
    assert missed == f"{vs.ED} p.1: left arm numbness\n", "the confirmed miss is the reviser's instruction"
    assert "missed.txt" in ctx.briefs["revise:bar:v001:0.0"]
    assert not [k for k in ctx.given if k.startswith("revise:bar:") and not k.startswith("revise:bar:v001")]
    bar = ctx.results["measure"]["bar"]
    assert [r["missing"] for r in bar["readings"]] == [1, 0] and bar["readings"][1]["visits"] == 1
    assert bar["repaired"] == {"facts": 1, "visits": 1, "entries_changed": 1} and bar["met"] is True
    assert {k.split(":")[2] for k in _measures(ctx) if k.startswith("measure:2:")} == {"v001"}
    assert "Left arm numbness." in ctx.results["measure"]["entry_texts"]["v001"]
    assert any("Left arm numbness." in r["cells"][2] for r in ctx.results["measure"]["rows"])
    entry = next(e for e in ctx.results["measure"]["entries"] if e["id"] == "v001")
    assert {"file": vs.ED, "page": 1} in entry["cites"], "the addition's page reaches the Source cell"
    assert "Repaired: 1 missing facts in 1 visits were sent back to be added (1 entries changed)." in _notes(ctx)


def test_misses_the_repair_does_not_fix_hold_bar_not_met_and_nothing_is_filed(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, _numb())
    step, outcome = cs.run(ctx)
    assert step == "measure" and outcome.stop_code == measure.NOT_MET, outcome
    assert "left arm numbness" in outcome.tried and not ctx.effects and "cite" not in ctx.results


def test_unsupported_sentences_in_a_small_task_hold_with_no_repair(tmp_path: Path) -> None:
    def s1_unheld(_key: str, answer: dict[str, Any]) -> dict[str, Any]:
        return {**answer, "supported": [s for s in answer["supported"] if s["s"] != 1]}

    ctx = Ctx(tmp_path, s1_unheld)
    step, outcome = cs.run(ctx)
    assert step == "measure" and outcome.stop_code == measure.NOT_MET
    assert not [k for k in ctx.given if k.startswith("revise:bar:")] and not ctx.effects


def test_a_task_at_or_over_the_rows_is_judged_pooled_on_a_disjoint_second_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At or over the rows wanted (here 4 on the made-up matter): reading 1 as found, before the repair, plus a
    disjoint reading 2 of the same rows. FALSIFIER: best-of-two passes on reading 2's clean sample."""
    monkeypatch.setattr(MR, "FACTS_WANTED", 4)
    ctx: Ctx

    def one_miss_in_reading_1(key: str, answer: dict[str, Any]) -> dict[str, Any]:
        if not key.startswith("measure:1:"):
            return answer
        m = re.search(r"(?m)^=== FILE: (.+?) \(fileId [^)]*\) ===\n\[p\.(\d+)\]", ctx.last_kept["pages.txt"].decode())
        assert m is not None
        return {**answer, "missing": [*answer["missing"], {"fact": "invented finding", "file": m[1], "p": int(m[2])}]}

    ctx = Ctx(tmp_path, one_miss_in_reading_1)
    step, outcome = cs.run(ctx)
    first = {k.split(":")[2] for k in _measures(ctx) if k.startswith("measure:1:")}
    second = {k.split(":")[2] for k in _measures(ctx) if k.startswith("measure:2:")}
    assert first and second and not first & second, "disjoint"
    assert step == "measure" and outcome.stop_code == measure.NOT_MET, outcome
    assert outcome.tried.startswith(f"rate: {len(first)} of "), "reading 1's misses as found, pooled"
    assert [k for k in ctx.given if k.startswith("revise:bar:")], "the misses were repaired between the readings"


# -- a hold's way out: a person's check, never a re-roll ---------------------------------------------------


def test_a_cleared_hold_files_as_it_was_left_never_reading_again_and_the_notes_say_a_person_checked(
    tmp_path: Path,
) -> None:
    ctx = Ctx(tmp_path, _numb())
    step, _ = cs.run(ctx)
    assert step == "measure"
    reads = len(_measures(ctx))
    ctx.cleared = "Checked by SMD against the pages: the numbness is in the ED note."
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert len(_measures(ctx)) == reads, "nothing read again"
    bar = ctx.results["measure"]["bar"]
    assert bar["met"] is False and bar["checked_by_smd"] is True and bar["readings"][0]["missing"] == 1
    notes = _notes(ctx)
    assert "A person at SMD checked this chronology before it was filed." in notes
    assert "did not meet that standard" in notes and "Reading 1:" in notes


def test_a_cleared_void_files_saying_the_check_could_not_be_completed(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, _blind_b)
    assert cs.run(ctx)[0] == "measure"
    ctx.cleared = "Checked by SMD."
    step, outcome = cs.run(ctx)
    assert step == "file", outcome
    notes = _notes(ctx)
    assert "The check could not be completed." in notes and "A person at SMD checked" in notes


# -- the kind ----------------------------------------------------------------------------------------------


def test_the_kind_declares_the_step_before_cite_and_its_two_stops() -> None:
    from document_deliverables.runs.core import declaration

    decl = declaration.load(cs.KIND / "kind.toml")
    order = list(decl.order)
    assert order.index("check") < order.index("measure") < order.index("cite")
    assert {"bar_not_met", "measure_void"} <= set(decl.stops)
    assert "measure" in next(s.after for s in decl.steps if s.id == "file")


def test_the_readers_brief_asks_for_what_is_missing_and_what_is_supported_with_pages_only() -> None:
    text = common.brief("measure", "v4")
    assert "{out_dir}/measure.json" in text and '"missing"' in text and '"supported"' in text
    assert "count" not in text.lower(), "the readers never count"
    assert MR.valid({"missing": [], "supported": []}, 0) == {"missing": [], "supported": []}
    assert MR.valid({"missing": [{"fact": "x", "file": "f", "p": "1"}], "supported": []}, 0) is None
