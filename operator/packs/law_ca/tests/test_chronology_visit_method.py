"""The chronology's one method end to end on a made-up matter, and a job planned on the retired one.

Every chronology, new or an update, labels the client's pages, cuts them into visits by code, reads each visit's
facts as a list, merges them, writes each visit's entry in the firm's form and checks it before cite, exhibits
and file. A job a seat planned on the retired gist method goes to a person at its next step and pays for nothing.
Every file, name and date here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.chronology.facts import packet as PK
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from document_deliverables.runs.api import Done, NeedHelp
from document_deliverables.runs.core import declaration, intake, store, versions
from document_deliverables.runs.core.registry import Registry


def test_three_visits_go_from_their_pages_to_a_filed_chronology(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    cut = {v["vid"]: (v["date"], v["pages"]) for v in ctx.results["visits"]["visits"]}
    assert cut == {
        "v001": ("2025-03-04", [[vs.ED, 1], [vs.ED, 2]]),
        "v002": ("2025-04-02", [[vs.PT, 1]]),
        "v003": ("2025-04-09", [[vs.PT, 1], [vs.PT, 2]]),
    }, "two sessions of one page are two visits; the picture continues the second"
    rows = vs.rows_filed(ctx)
    assert [r[0] for r in rows] == ["03/04/2025", "04/02/2025", "04/09/2025"]
    assert [r["cells"][3] for r in ctx.results["cite"]["rows"]] == [
        f"{vs.ED} pp. 1-2",
        f"{vs.PT} p. 1",
        f"{vs.PT} pp. 1-2",
    ]
    assert [r[3] for r in rows] == ["(Exhibit 1 - p. 1-2)", "(Exhibit 2 - p. 1)", "(Exhibit 2 - p. 1-2)"]
    assert "Neck pain 6 of 10" in rows[1][2] and "Neck pain 4 of 10" not in rows[1][2], "a session's own lines"
    assert not [r for r in rows if "FILE:" in r[2]], "the Source cell carries the pages, the summary none"
    assert "range of motion improved by 10 degrees" in rows[2][2], "the transcribed picture is read for facts"
    keys = [k for k, _ in ctx.calls]
    assert keys.index("transcribe:0") < keys.index("labels:0") < keys.index("facts:v001:0.0") < keys.index("form")
    assert {k for k in keys if k.startswith("repair:")} == set(), "a faithful entry needs no repair"


def test_every_chronology_new_or_an_update_is_planned_on_the_one_method(tmp_path: Path) -> None:
    decl = declaration.load(cs.KIND / "kind.toml")
    assert "method" not in decl.inputs, "no job can name another way"
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert ctx.results["inventory"]["method"] == common.VISIT_FACTS
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    (tmp_path / "update").mkdir()
    update = cs.Ctx(tmp_path / "update", case="update")
    cs.run(update, until="inventory")
    assert update.results["inventory"]["method"] == common.VISIT_FACTS


@pytest.mark.parametrize("planned", [{"method": "gist"}, {}], ids=["gist", "before methods were recorded"])
def test_a_task_planned_on_the_retired_method_goes_to_a_person_at_its_next_step(
    tmp_path: Path, planned: dict[str, str]
) -> None:
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx, until="pages")
    for step in ("inventory", "pages"):
        ctx.results[step].pop("method")
        ctx.results[step] |= planned
    paid = len(ctx.calls)
    step, outcome = cs.run(ctx)
    assert step == "read" and isinstance(outcome, NeedHelp) and outcome.stop_code == common.METHOD_RETIRED, outcome
    assert len(ctx.calls) == paid, "nothing more is run or paid for"
    assert common.METHOD_RETIRED in declaration.load(cs.KIND / "kind.toml").stops


def test_a_held_task_of_version_one_resumes_unless_it_stood_past_whose(tmp_path: Path) -> None:
    decl = declaration.load(cs.KIND / "kind.toml")
    assert decl.version == 5 and decl.resumes_from == (1, 2, 3, 4)
    st = store.Store(tmp_path / "state.db")
    registry = Registry([cs.KIND.parent])
    inputs = {"matter": "FX-0412", "ask": "a chronology", "client_name": "Dana Whitcombe", "pages_left": 10}
    task_id = intake.submit(
        st, registry, kind="medical_chronology", inputs=inputs, routine_id="r", reply_to=None, now=0
    )
    done = ["library", "inventory", "sort", "pages", "read", "whose"]
    with st.tx() as conn:
        conn.execute("UPDATE jobs SET kind_version = 1 WHERE id = ?", (task_id,))
        for step in done:
            conn.execute(
                "INSERT INTO step_results (task_id, step, input_hash, generation, result_json, result_hash, source, "
                "committed_at) VALUES (?, ?, 'h', 1, '{}', 'r', 'step', 0)",
                (task_id, step),
            )
    for cursor, resumes in (("read", True), ("labels", True), ("write", False)):
        with st.tx() as conn:
            conn.execute("UPDATE jobs SET cursor_step = ? WHERE id = ?", (cursor, task_id))
        problem = versions.incompatibility(st.conn, task_id, 1, 1, decl)
        assert (problem is None) is resumes, (cursor, problem)


def _page_check_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The page check's own tests run it; the visit-facts flow runs none (copy B ran none)."""
    from packs.law_ca.chronology import visit_write

    monkeypatch.setattr(visit_write, "PAGE_CHECK", True)


def test_an_entry_the_page_check_still_holds_stops_the_task_naming_the_visit_and_what_was_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page_check_on(monkeypatch)
    wrong = {
        **vs.FACTS,
        (vs.ED, 1): [*vs.FACTS[(vs.ED, 1)], {"cat": "vital", "fact": "temperature 103.9", "value": "103.9"}],
    }
    monkeypatch.setattr(vs, "FACTS", wrong)  # a reader that put a value on a page that does not print it
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "check" and isinstance(outcome, NeedHelp) and outcome.stop_code == "entry_held", (step, outcome)
    assert "visit v001 (03/04/2025, NORTHGATE MEDICAL CENTER)" in outcome.tried and "103.9" in outcome.tried
    assert "repair:v001" in [k for k, _ in ctx.calls], "one repair run first"
    assert ctx.effects == [], "nothing is filed"


#: The ED visit's entry as the prose writer gives it with every fact its pages hold (the measuring readers find each).
PROSE_WHOLE = vs.PROSE_ED.replace(
    "p. 1)\n\n## INDEX",
    "p. 1)\n\nFindings\n\nBP 142/90. Pulse 88. (FILE: Northgate_ED_Record.pdf, p. 1)\n\nDiagnoses\n\nCervical strain. "
    "Ibuprofen 600 mg. Follow up in two weeks. (FILE: Northgate_ED_Record.pdf, p. 2)\n\n## INDEX",
).encode()


def test_a_visit_whose_every_row_names_a_page_it_was_not_shown_is_written_from_its_pages_after_one_reread(
    tmp_path: Path,
) -> None:
    ctx = vs.Ctx(tmp_path)
    stray = {"rows": [{"cat": "exam", "fact": "lungs clear", "neg": False, "file": vs.ED, "p": 9}]}
    ctx.over["facts:v001:0.0"] = {"rows.json": stray}
    ctx.over["prose:"] = {"map.md": PROSE_WHOLE}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert "facts:v001:0.0:reread" in [k for k, _ in ctx.calls]
    assert "Neck pain after a rear-end collision." in ctx.results["check"]["entry_texts"]["v001"]


@pytest.mark.parametrize("bad", [{}, {"rows.json": {"rows": "none"}}], ids=["no_file", "wrong_shape"])
def test_a_reading_that_cannot_be_used_twice_ends_no_task_its_visit_is_written_from_its_pages(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    """FALSIFIER: the step goes to help, and hundreds of good readings stop with one bad one (2026-12-29)."""
    ctx = vs.Ctx(tmp_path)
    ctx.over["facts:v001:0.0:again"] = bad
    ctx.over["facts:v001:0.0"] = bad
    ctx.over["prose:"] = {"map.md": PROSE_WHOLE}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    keys = [k for k, _ in ctx.calls]
    assert keys.count("facts:v001:0.0") == 1 and keys.count("facts:v001:0.0:again") == 1
    assert "gap:v001:0.0" not in keys, "nothing to add to"
    assert [n["vid"] for n in ctx.results["merge"]["no_row"]] == ["v001"]
    assert [r[0] for r in vs.rows_filed(ctx)] == ["03/04/2025", "04/02/2025", "04/09/2025"], "no visit is lost"
    assert "Neck pain after a rear-end collision." in ctx.results["check"]["entry_texts"]["v001"]


def test_an_entry_the_writer_cannot_give_twice_is_written_from_its_pages(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["write:v001"] = {}
    ctx.over["prose:"] = {"map.md": PROSE_WHOLE}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert "Ibuprofen 600 mg" in ctx.results["check"]["entry_texts"]["v001"]


def test_an_entry_with_facts_neither_writer_can_give_is_never_left_out_in_silence(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["write:v001"] = {}
    ctx.over["prose:"] = {"map.md": b"## ENTRIES\nnone in this chunk\n\n## INDEX\n"}
    step, outcome = cs.run(ctx)
    assert step == "write" and isinstance(outcome, NeedHelp) and "prose:v001" in outcome.tried


@pytest.mark.parametrize("given", ["another_chunk", "a_dropped_row"])
def test_a_visit_whose_reading_gave_facts_is_never_left_out_when_the_second_writer_finds_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    """FALSIFIER: the chronology files without the visit, noted as holding no medical fact."""
    ctx = vs.Ctx(tmp_path)
    if given == "another_chunk":
        whole = PK.Packet.chunks
        monkeypatch.setattr(PK.Packet, "chunks", lambda self, *_a, **_k: whole(self, 1))
        ctx.over["facts:v001:0.1"] = {}
    else:
        stray = {"cat": "exam", "fact": "lungs clear", "neg": False, "file": vs.ED, "p": 9}
        ctx.over["facts:v001:0.0"] = {"rows.json": {"rows": [stray]}}
    ctx.over["prose:"] = {"map.md": b"## ENTRIES\nnone in this chunk\n\n## INDEX\n"}
    step, outcome = cs.run(ctx)
    assert step == "write" and isinstance(outcome, NeedHelp) and "prose:v001" in outcome.tried


def test_a_picture_the_reader_cannot_give_twice_is_named_as_left_out_and_the_task_goes_on(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["transcribe:0"] = {}
    vs.measure_passes(ctx)  # the stand-in fact reader still states that page's facts; no real one could
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["labels"]["failed_pages"] == [f"{vs.PT}#2"]


def test_a_label_reply_not_in_the_label_shape_labels_nothing_and_the_pages_are_cut_by_their_own_lines(
    tmp_path: Path,
) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["labels:"] = {"labels.json": {"no": "pages"}}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["labels"]["labels"] == {}
    assert [v["date"] for v in ctx.results["visits"]["visits"] if v["date"]] == [
        "2025-03-04",
        "2025-04-02",
        "2025-04-09",
    ]


def test_a_form_that_names_no_heading_goes_to_a_person_and_never_invents_one(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    docx = cs.paper.docx([("table", [vs.FORM["columns"], ["x"] * 4])])
    ctx.over["form"] = {"form.json": {**vs.FORM, "headings": []}, "chronology.docx": docx}
    step, outcome = cs.run(ctx)
    assert step == "write" and isinstance(outcome, NeedHelp) and "no heading" in outcome.tried


def test_each_label_run_holds_ten_record_pages_of_one_file_in_the_old_routes_form(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx, until="labels")
    sent = {k: v for k, v in ctx.briefs.items() if k.startswith("labels:")}
    assert set(sent) == {"labels:0", "labels:1"} and all(b == common.brief("labels", "v4") for b in sent.values())


def test_care_no_visit_took_is_read_as_an_undated_entry_filed_last_with_no_date_to_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alone = vs.PICTURE_TEXT.replace("Daily Treatment Notes (continued)", "HOME EXERCISE PROGRAM")
    monkeypatch.setattr(vs, "PICTURE_TEXT", alone)  # a document of its own that prints no date
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert [(v["vid"], v["date"]) for v in ctx.results["visits"]["visits"]][-1] == ("u001", None)
    rows = vs.rows_filed(ctx)
    assert [r[0] for r in rows] == ["03/04/2025", "04/02/2025", "04/09/2025", "Date not stated"]
    assert "range of motion improved by 10 degrees" in rows[-1][2]
    assert ctx.results["cite"]["rows"][-1]["cells"][3] == f"{vs.PT} p. 2"
    assert not [c for c in ctx.results["cite"]["checks"] if c["row"] == 4 and c["field"] == "date"]


def _repair_drops_the_temperature(kept: dict[str, bytes]) -> dict[str, Any]:
    """A repair run that takes out the one sentence no page states, keeping the paragraph's other words."""
    request = json.loads(kept["request.json"])
    para = next(p for p in request["paragraphs"] if "103.9" in p["text"])
    text = re.sub(r"\s*\(FILE:[^)]*\)", "", para["text"]).replace(" Temperature 103.9.", "")
    page = next(p["id"] for p in request["pages"] if p["id"].endswith("-p1"))
    return {"repair.json": {"replace": [{"id": para["id"], "t": text, "pages": [page]}], "add": [], "drop": []}}


def test_an_entry_the_repair_corrects_is_filed_as_corrected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _page_check_on(monkeypatch)
    wrong = {
        **vs.FACTS,
        (vs.ED, 1): [*vs.FACTS[(vs.ED, 1)], {"cat": "vital", "fact": "temperature 103.9", "value": "103.9"}],
    }
    monkeypatch.setattr(vs, "FACTS", wrong)
    ctx = vs.Ctx(tmp_path)
    ctx.over["repair:"] = _repair_drops_the_temperature
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert "103.9" in ctx.results["write"]["entry_texts"]["v001"], "as written, before the page check"
    assert "103.9" not in vs.rows_filed(ctx)[0][2] and "Pulse 88" in vs.rows_filed(ctx)[0][2]


# ---------------------------------------------------------------------------
# The page check's length check, and a visit with no row whose pages carry care
# ---------------------------------------------------------------------------


def test_each_visit_carries_the_old_routes_word_ceiling_and_its_packet_states_it(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    cs.run(ctx, until="facts")
    assert {v["vid"]: v["words"] for v in ctx.results["visits"]["visits"]} == {"v001": 500, "v002": 500, "v003": 500}
    assert "| the whole entry at most 500 words]" in ctx.blobs_text("facts:v001:0.0")


def test_an_entry_over_one_and_a_half_times_its_ceiling_is_asked_once_to_be_shorter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _page_check_on(monkeypatch)
    from packs.law_ca.chronology.pagecheck import words as PW

    monkeypatch.setattr(PW, "FLOOR", 4)
    monkeypatch.setattr(PW, "PER_PAGE", 2)  # a ceiling of 4 words a visit: every entry is over it
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    request = json.loads(ctx.blobs_text("repair:v001", "request.json"))
    assert request["shorten"]["to_words"] == 4, "length is a repair class, never a hold"


def test_a_visit_with_no_row_whose_pages_carry_care_is_written_by_the_prose_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["merge"]["no_row"] == [{"vid": "v001", "why": "prose", "pages": [[vs.ED, 1], [vs.ED, 2]]}]
    request = ctx.blobs_text("prose:v001.1", "request.txt")
    assert request.startswith("[visit v001 | date of service 03/04/2025 | NORTHGATE MEDICAL CENTER |")
    assert '["Chief Complaint & History", "Findings", "Diagnoses",' in ctx.briefs["prose:v001.1"], (
        "the firm's menu, filled"
    )
    entry = ctx.results["check"]["entry_texts"]["v001"]
    assert entry.splitlines()[:2] == ["03/04/2025", "NORTHGATE MEDICAL CENTER | Chief Complaint & History"]
    rows = vs.rows_filed(ctx)
    assert rows[0][0] == "03/04/2025" and "Neck pain after a rear-end collision." in rows[0][2]
    assert ctx.results["cite"]["rows"][0]["cells"][3] == f"{vs.ED} p. 1" and rows[0][3] == "(Exhibit 1 - p. 1)"
    assert ctx.results["cite"]["not_written"] == []


def test_a_prose_answer_with_no_entry_lists_the_visit_as_holding_no_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    ctx.over["prose:"] = {"map.md": b"## ENTRIES\nnone in this chunk\n\n## INDEX\n"}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert [r[0] for r in vs.rows_filed(ctx)] == ["04/02/2025", "04/09/2025"]
    assert ctx.results["write"]["no_row"] == [{"date": "2025-03-04", "provider": vs.NORTHGATE, "why": "no_fact"}]


def test_a_prose_answer_of_two_entries_goes_to_help_naming_the_visit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    more = "\n\n03/05/2025\nX | Findings\n\nMore. (FILE: Northgate_ED_Record.pdf, p. 2)\n\n## INDEX"
    ctx.over["prose:"] = {"map.md": vs.PROSE_ED.replace("\n\n## INDEX", more).encode()}
    step, outcome = cs.run(ctx)
    assert step == "write" and isinstance(outcome, NeedHelp), (step, outcome)
    assert "visit v001" in outcome.tried and "2 entries" in outcome.tried


def test_a_paragraph_an_earlier_one_of_the_visit_already_holds_is_removed_before_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    again = "\n\nFindings\n\nNeck pain after a rear-end collision. (FILE: Northgate_ED_Record.pdf, p. 1)\n\n## INDEX"
    ctx.over["prose:"] = {"map.md": vs.PROSE_ED.replace("\n\n## INDEX", again).encode()}
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    entry = ctx.results["write"]["entry_texts"]["v001"]
    assert entry.count("Neck pain after a rear-end collision.") == 1 and "Findings" not in entry


def test_a_fact_entry_stating_a_paragraph_twice_is_filed_with_it_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from packs.law_ca.chronology import visit_write
    from packs.law_ca.chronology.facts import finish as FF, write as FW

    real = FF.write_rows

    def twice(ask: Any, rows: Any, hd: Any, key: str, per_row: float, ignore: list[str]) -> Any:
        w = real(ask, rows, hd, key, per_row, ignore)
        first = w.paras[0]
        w.paras = [*w.paras, FW.Para("Diagnoses", first.text, list(first.rows))]  # a heading the visit lacks
        return w

    monkeypatch.setattr(visit_write.FF, "write_rows", twice)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    entry = ctx.results["write"]["entry_texts"]["v002"]
    assert entry.count("Neck pain 6 of 10.") == 1 and "Diagnoses" not in entry
    assert ctx.results["write"]["written"]["v002"]["repeats_dropped"] == 1


def test_a_gap_run_empty_twice_adds_no_row_and_the_task_goes_on(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["gap:v002:0.0"] = {"rows.json": {"none": True}}  # and its :again
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["facts"]["empty"] == ["gap:v002:0.0"]
    assert "Therapeutic exercise 25 minutes" in ctx.results["write"]["entry_texts"]["v002"]


PROSE_LINE = "Neck pain after a rear-end collision. (FILE: Northgate_ED_Record.pdf, p. 1)"


def test_a_prose_entry_is_page_checked_with_its_one_repair_though_entries_from_rows_are_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vs.no_rows_for_the_ed(monkeypatch)
    ctx = vs.Ctx(tmp_path)
    wrong = "Neck pain after a rear-end collision. Temperature 103.9. (FILE: Northgate_ED_Record.pdf, p. 1)"
    ctx.over["prose:"] = {"map.md": vs.PROSE_ED.replace(PROSE_LINE, wrong).encode()}
    step, outcome = cs.run(ctx)
    assert step == "check" and isinstance(outcome, NeedHelp) and outcome.stop_code == "entry_held", (step, outcome)
    assert "visit v001" in outcome.tried and "103.9" in outcome.tried
    assert [k for k, _ in ctx.calls if k.startswith("repair:")] == ["repair:v001"], "the prose entry's one repair"
