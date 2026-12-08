"""The visit-facts method end to end on a made-up matter, and the opt-in that keeps every other job as it was.

A job planned with the ``method`` input ``visit_facts`` labels the client's pages, cuts them into visits by
code, reads each visit's facts as a list, merges them, writes each visit's entry in the firm's form and checks
it against its pages before cite, exhibits and file. A job planned without it runs exactly as before: no run
of the method, the same requests word for word, and a job held before the release resumes where it stood.
Every file, name and date here is invented.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from workrunner.api import Done, NeedHelp
from workrunner.core import declaration, intake, store, versions
from workrunner.core.registry import Registry

#: The runs only the visit-facts method makes.
METHOD_RUNS = ("transcribe:", "labels:", "facts:", "gap:", "form", "write:", "prose:", "revise:", "repair:")
NEW_STEPS = ("labels", "visits", "facts", "merge", "revise")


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
    assert [r[3] for r in rows] == [f"{vs.ED} pp. 1-2", f"{vs.PT} p. 1", f"{vs.PT} pp. 1-2"]
    assert "Neck pain 6 of 10" in rows[1][2] and "Neck pain 4 of 10" not in rows[1][2], "a session's own lines"
    assert not [r for r in rows if "FILE:" in r[2]], "the Source cell carries the pages, the summary none"
    assert "range of motion improved by 10 degrees" in rows[2][2], "the transcribed picture is read for facts"
    keys = [k for k, _ in ctx.calls]
    assert keys.index("transcribe:0") < keys.index("labels:0") < keys.index("facts:v001:0.0") < keys.index("form")
    assert {k for k in keys if k.startswith("repair:")} == set(), "a faithful entry needs no repair"


class Recording(cs.Ctx):
    """chron_support's runner, keeping every run's key, brief and inputs."""

    def __init__(self, tmp: Path) -> None:
        tmp.mkdir()
        super().__init__(tmp)
        self.sent: list[tuple[str, str, str]] = []

    def work(self, call_key: str, brief: str, *, reads: list[Any], **kw: Any) -> dict[str, Any]:
        digest = hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()
        self.sent.append((call_key, hashlib.sha256(brief.encode()).hexdigest(), digest))
        return super().work(call_key, brief, reads=reads, **kw)


def test_a_new_chronology_naming_no_method_is_planned_with_visit_facts(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path, method=None)
    ctx.inputs_all.pop("method", None)  # the gist helper names gist; a real request names none
    step, outcome = cs.run(ctx)
    assert ctx.results["inventory"]["method"] == common.VISIT_FACTS
    assert step == "file" and isinstance(outcome, Done), (step, outcome)


def test_an_update_naming_no_method_is_planned_with_gist(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path, case="update")
    assert "method" not in ctx.inputs_all
    cs.run(ctx)
    assert ctx.results["inventory"]["method"] == common.GIST


def test_an_update_naming_visit_facts_goes_to_a_person(tmp_path: Path) -> None:
    ctx = cs.Ctx(tmp_path, case="update", inputs={"method": "visit_facts"})
    step, outcome = cs.run(ctx)
    assert step == "inventory" and isinstance(outcome, NeedHelp) and outcome.stop_code == "method_unknown"


def test_a_job_on_the_gist_method_runs_no_run_of_visit_facts_and_sends_the_v3_briefs_word_for_word(
    tmp_path: Path,
) -> None:
    ctx = cs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert ctx.results["inventory"]["method"] == common.GIST
    assert all(ctx.results[s] == {"method": common.GIST} for s in NEW_STEPS), "the new steps pass at no cost"
    assert not [k for k, _ in ctx.calls if k.startswith(METHOD_RUNS)]
    named = {"read": "read", "sort": "sort", "write": "write", "check": "check", "images": "image"}
    for key, _ in ctx.calls:
        assert ctx.briefs[key] == common.brief(named[key.split(":")[0]], "v3"), key


def test_a_job_planned_before_the_release_and_one_planned_after_send_the_same_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(common, "BRIEFS", "v3")  # planned by yesterday's release
    before = Recording(tmp_path / "before")
    cs.run(before)
    monkeypatch.setattr(common, "BRIEFS", "v4")
    after = Recording(tmp_path / "after")
    cs.run(after)
    assert before.sent and before.sent == after.sent, "every run's key, brief and inputs alike: each replays free"
    assert before.results["inventory"]["briefs"] == "v3", "a held job keeps the version it was planned with"


def test_a_held_job_of_version_one_resumes_unless_it_stood_past_whose(tmp_path: Path) -> None:
    decl = declaration.load(cs.KIND / "kind.toml")
    assert decl.version == 2 and decl.resumes_from == (1,)
    st = store.Store(tmp_path / "state.db")
    registry = Registry([cs.KIND.parent])
    inputs = {"matter": "FX-0412", "ask": "a chronology", "client_name": "Dana Whitcombe", "pages_left": 10}
    job_id = intake.submit(st, registry, kind="medical_chronology", inputs=inputs, routine_id="r", reply_to=None, now=0)
    done = ["library", "inventory", "sort", "pages", "read", "whose"]
    with st.tx() as conn:
        conn.execute("UPDATE jobs SET kind_version = 1 WHERE id = ?", (job_id,))
        for step in done:
            conn.execute(
                "INSERT INTO step_results (job_id, step, input_hash, generation, result_json, result_hash, source, "
                "committed_at) VALUES (?, ?, 'h', 1, '{}', 'r', 'step', 0)",
                (job_id, step),
            )
    for cursor, resumes in (("read", True), ("labels", True), ("write", False)):
        with st.tx() as conn:
            conn.execute("UPDATE jobs SET cursor_step = ? WHERE id = ?", (cursor, job_id))
        problem = versions.incompatibility(st.conn, job_id, 1, 1, decl)
        assert (problem is None) is resumes, (cursor, problem)


@pytest.mark.parametrize("given", ["something_else", "VISIT_FACTS"])
def test_a_method_the_kind_does_not_know_goes_to_a_person_before_anything_is_read(tmp_path: Path, given: str) -> None:
    ctx = vs.Ctx(tmp_path, method=given)
    step, outcome = cs.run(ctx)
    assert step == "inventory" and isinstance(outcome, NeedHelp) and outcome.stop_code == "method_unknown"
    assert ctx.calls == []


def _page_check_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The page check's own tests run it; the visit-facts flow runs none (copy B ran none)."""
    from packs.law_ca.chronology import visit_write

    monkeypatch.setattr(visit_write, "PAGE_CHECK", True)


def test_an_entry_the_page_check_still_holds_stops_the_job_naming_the_visit_and_what_was_not_found(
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


def test_a_visit_whose_every_row_names_a_page_it_was_not_shown_goes_to_help_after_one_reread(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    stray = {"rows": [{"cat": "exam", "fact": "lungs clear", "neg": False, "file": vs.ED, "p": 9}]}
    ctx.over["facts:v001:0.0"] = {"rows.json": stray}
    step, outcome = cs.run(ctx)
    assert step == "merge" and isinstance(outcome, NeedHelp) and outcome.stop_code == "work_failed"
    assert "visit v001" in outcome.tried
    assert "facts:v001:0.0:reread" in [k for k, _ in ctx.calls]


def test_a_run_that_leaves_no_answer_runs_once_more_and_a_second_empty_one_goes_to_help(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["facts:v002:0.0:again"] = {}
    ctx.over["facts:v002:0.0"] = {}
    step, outcome = cs.run(ctx)
    assert step == "facts" and isinstance(outcome, NeedHelp) and "facts:v002:0.0" in outcome.tried
    keys = [k for k, _ in ctx.calls]
    assert keys.count("facts:v002:0.0") == 1 and keys.count("facts:v002:0.0:again") == 1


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
    assert "range of motion improved by 10 degrees" in rows[-1][2] and rows[-1][3] == f"{vs.PT} p. 2"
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
    assert "Chief Complaint & History / Findings" in ctx.briefs["prose:v001.1"], "the firm's menu, filled"
    entry = ctx.results["check"]["entry_texts"]["v001"]
    assert entry.splitlines()[:2] == ["03/04/2025", "NORTHGATE MEDICAL CENTER | Chief Complaint & History"]
    rows = vs.rows_filed(ctx)
    assert rows[0][0] == "03/04/2025" and "Neck pain after a rear-end collision." in rows[0][2]
    assert rows[0][3] == f"{vs.ED} p. 1"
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


def test_a_gap_run_empty_twice_adds_no_row_and_the_job_goes_on(tmp_path: Path) -> None:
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
