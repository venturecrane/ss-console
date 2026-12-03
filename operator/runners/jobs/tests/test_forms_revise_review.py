"""A change to a filed form response, held to the review of 2026-12-02: each
test fails on the code before its fix. Every value here is invented."""

from __future__ import annotations

import copy
import inspect
import json
import re
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.shared import Inches
from lxml import etree

from jobs.drafting.forms import answer_render, catalog, checks, lane_hook, revise_hook, revise_stage
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.paper import write as write_mod

from test_forms_answer_stage import Door
from test_forms_revise import (
    INCOME,
    SAMPLE,
    STAFF,
    _delivered,
    _filed,
    _inp,
    _none,
    _pol,
    _record,
    _reply,
    _revise,
    _run,
    _six_four,
    aim,
    find,
    _write,
)


def _unnamed(tmp_path: Path, change: str, *replies: Any, src: Path | None = None) -> Door:
    """A series written: its numbers the change does not name one by one keep what the file gives."""
    door = Door(*replies)
    src = src or _filed(tmp_path / "filed.docx", staff=False)
    head = re.search(r"the (\d+) series", change)
    assert head
    keys = revise_stage.read_filed(src).responses.keys
    series = aim(*((n, head.group(0)) for n in keys if n.split(".")[0] == head.group(1)))
    with pytest.raises(revise_stage.Held) as held:
        _revise(src, change, door, series)
    assert held.value.reason == "over_cap"
    return door


def test_a_response_the_change_does_not_name_cannot_lose_its_value(tmp_path: Path) -> None:
    gone = {"number": "2.2", "kind": "no_information"}
    door = _unnamed(tmp_path, "Please tidy the 2 series.", _reply(gone), _reply(gone))
    assert len(door.calls) == 2 and "comes back as no_information" in door.calls[1]["messages"][0]["content"]


def test_a_response_the_change_does_not_name_cannot_drop_a_line(tmp_path: Path) -> None:
    empty = {"number": "6.4", "kind": "answered", "items": [{"name": "Example Clinic", "parts": {"b": {
        "text": "Example Clinic", "cites": [{"file": "records-a.pdf", "page": 1, "excerpt": "Example Clinic"}]}}}]}  # fmt: skip
    door = _unnamed(tmp_path, "Please tidy the 6 series.", _reply(empty), _reply(empty))
    assert "no longer gives the value the file gives for (a)" in door.calls[1]["messages"][0]["content"]


def test_an_office_lead_in_is_no_value_that_keeps_the_answer(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx", staff=False)
    d = docx.Document(str(src))
    ps = d.paragraphs
    at = next(i for i, p in enumerate(ps) if p.text.startswith("RESPONSE TO FORM INTERROGATORY NO. 2.2"))
    ps[at + 1].insert_paragraph_before("Responding party responds as follows:")
    d.save(str(src))
    gone = {"number": "2.2", "kind": "not_applicable"}
    door = _unnamed(tmp_path, "Please tidy the 2 series.", _reply(gone), _reply(gone), src=src)
    assert "No. 2.2 no longer gives the value the file gives" in door.calls[1]["messages"][0]["content"]


# ---- 2: a line whose words stay keeps its filed text --------------------------------------------------
def test_a_client_marker_the_office_took_out_stays_out(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx")
    assert "{{" in revise_stage.read_filed(src).lines("2.2")[0]
    d = docx.Document(str(src))
    for p in d.paragraphs:
        if "{{" in p.text:
            p.text = re.sub(r"\s*\{\{[^}]*\}\}", "", p.text)
    d.save(str(src))
    same22 = {"number": "2.2", "kind": "answered", "items": [{"text": "June 1, 1980", "cites": [
        {"file": "records-a.pdf", "page": 4, "excerpt": "born on June 1, 1980"}]}]}  # fmt: skip
    _f, got = _revise(src, "In 2.2 and 8.4: she earned $4,000 a month.", Door(_reply(same22), _reply(INCOME)))
    assert list(got.changed) == ["8.4"]  # 2.2's words stay: its filed line, with no marker put back


# ---- 3: an answer goes after the firm's objection ------------------------------------------------------
def test_an_objection_only_response_gets_its_answer_after_the_objection(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx")
    d = docx.Document(str(src))
    ps = d.paragraphs
    at = next(i for i, p in enumerate(ps) if p.text == "RESPONSE TO FORM INTERROGATORY NO. 8.4:")
    ps[at + 1].text = "Responding party objects to this interrogatory as vague as to an invented term."
    d.save(str(src))
    filed, got = _revise(src, "In 8.4, she earned $4,000 a month.", Door(_reply(INCOME)))
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    texts = [p.text for p in docx.Document(str(out)).paragraphs]
    assert texts[at + 1 : at + 3] == [ps[at + 1].text, "$4,000 per month"]


# ---- 6: a sentence with a value is never layout ---------------------------------------------------------
@pytest.mark.parametrize(
    "change",
    ["Put each subpart on its own line and make it $4,000.", 'Put "Suite 2" on its own line.', "Indent 8.4."],
)
def test_a_sentence_carrying_a_value_is_never_layout_only(change: str) -> None:
    assert not revise_stage.layout_only(change)
    assert revise_stage.layout_only("Please put each subpart on its own line.")


def test_a_response_number_a_layout_change_names_is_no_value() -> None:
    assert revise_stage.layout_only("Please put each subpart of 6.4 on its own line.")


# ---- 7: only policy-filled numbers named ------------------------------------------------------------------
def test_naming_only_a_number_the_firms_policy_fills_holds() -> None:
    with pytest.raises(revise_stage.Held, match="structure_change"):
        revise_stage.plan(("17.1",), _pol(), catalog.load())


# ---- 8: a quote excuses only its own response's line, as whole words ---------------------------------------
def test_a_quote_about_another_response_does_not_excuse_a_dropped_office_line(tmp_path: Path) -> None:
    change = 'In 6.4 add Sample Imaging, 22 Test Road. In 8.4 take out "Suite 2".'
    dropped = _reply(_six_four("Example Clinic, 100 Sample Way", "records-a.pdf"))
    with pytest.raises(revise_stage.Held, match="Suite 2"):
        _revise(_filed(tmp_path / "filed.docx"), change, Door(dropped, dropped))


def test_a_quote_matches_whole_words_only() -> None:
    assert revise_stage.lost(["(a) x, suite 20"], [], ["suite 2"]) == ["(a) x, suite 20"]
    assert revise_stage.lost(["(a) x, suite 2"], [], ["suite 2"]) == []


# ---- 9: a resumed job pays only for the sections still to write ---------------------------------------------
def test_a_resumed_change_skips_the_sections_it_already_wrote(tmp_path: Path) -> None:
    cat = catalog.load()
    src = _filed(tmp_path / "filed.docx")
    change = "In 6.4 add Sample Imaging, 22 Test Road. In 8.4, she earned $4,000 a month."
    kept: dict[str, revise_stage.Saved] = {}
    priced: list[int] = []
    filed = revise_stage.read_filed(src)
    keys = find(change, filed.responses.keys).keys
    six = _reply(_six_four("Example Clinic, 100 Sample Way, Suite 2", "FILED"))
    first = Door(six)  # the job stops after section 6 (no reply for section 8)
    with pytest.raises(Exception):
        revise_stage.revise(filed, _delivered(), change, _inp(), _pol(), _write(first, cat), cat, keys,
                            price=priced.append, keep=kept.__setitem__)  # fmt: skip
    assert list(kept) == ["6.0"]
    again = Door(_reply(INCOME))
    got = revise_stage.revise(filed, _delivered(), change, _inp(), _pol(), _write(again, cat), cat, keys,
                              price=priced.append, done=kept)  # fmt: skip
    assert len(again.calls) == 1 and got.calls == 1 and priced[1] < priced[0]
    assert set(got.changed) == {"6.4", "8.4"}


def _saved_eight(tmp_path: Path) -> tuple[Any, dict[str, Any]]:
    """Section 8 written and saved for "No. 8.4 is $4,000"."""
    cat = catalog.load()
    filed = revise_stage.read_filed(_filed(tmp_path / "filed.docx"))
    change = "In 8.4, she earned $4,000 a month."
    kept: dict[str, Any] = {}
    revise_stage.revise(filed, _delivered(), change, _inp(), _pol(), _write(Door(_reply(INCOME)), cat), cat,
                        find(change, filed.responses.keys).keys, keep=kept.__setitem__)  # fmt: skip
    return filed, kept


def _resume(filed: Any, change: str, kept: dict[str, Any], door: Door, base: str = "") -> Any:
    cat = catalog.load()
    keys = find(change, filed.responses.keys).keys
    return revise_stage.revise(filed, _delivered(), change, _inp(), _pol(), _write(door, cat), cat, keys,
                               done=kept, base=base)  # fmt: skip


def test_a_section_saved_for_another_change_is_written_again(tmp_path: Path) -> None:
    filed, kept = _saved_eight(tmp_path)
    five = copy.deepcopy(INCOME)
    five["items"][0].update(text="$5,000 per month")
    five["items"][0]["cites"][0]["excerpt"] = "earned $5,000 a month"
    door = Door(_reply(five))
    got = _resume(filed, "In 8.4, she earned $5,000 a month.", kept, door)
    assert len(door.calls) == 1 and got.changed["8.4"] == ["$5,000 per month"]


def test_a_section_saved_for_fewer_responses_is_written_again(tmp_path: Path) -> None:
    filed, kept = _saved_eight(tmp_path)
    door = Door(_reply(INCOME, *_none("8.5")))
    _resume(filed, "In 8.4, she earned $4,000 a month.\nNo. 8.5 has none.", kept, door)
    assert len(door.calls) == 1


def test_a_section_saved_against_another_filed_file_is_written_again(tmp_path: Path) -> None:
    filed, kept = _saved_eight(tmp_path)
    door = Door(_reply(INCOME))
    _resume(filed, "In 8.4, she earned $4,000 a month.", kept, door, base="e" * 64)
    assert len(door.calls) == 1
    again = Door()
    _resume(filed, "In 8.4, she earned $4,000 a month.", kept, again)  # the same change to the same file: no call
    assert again.calls == []


def test_the_job_saves_each_written_section_where_a_resume_reads_it(tmp_path: Path, monkeypatch) -> None:
    from jobs.drafting.revise import set_units

    monkeypatch.setattr(set_units, "new_findings", lambda *_a: [])
    run = _run(tmp_path, "In 8.4, she earned $4,000 a month.", Door(_reply(INCOME)))
    run._write = lambda n, d: (run.data / n).write_text(json.dumps(d))
    revise_hook._revise(run, _record())
    saved = json.loads((run.data / revise_hook.SECTIONS).read_text())
    assert list(saved) == ["8.0"]
    run.doorway = Door()  # a rerun of the stage makes no call
    run.job.request_text = "In 8.4, she earned $4,000 a month."
    revise_hook._revise(run, _record())
    assert run.doorway.calls == []


# ---- 10: lines aligned by their words; a new line cloned from its own kind -----------------------------------
def test_an_added_item_leaves_the_filed_paragraphs_and_clones_its_own_kind(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx")
    d = docx.Document(str(src))
    for p in d.paragraphs:
        if p.text.startswith("("):
            p.paragraph_format.left_indent = Inches(0.5)
    d.save(str(src))
    before = {p.text: etree.tostring(p._p) for p in docx.Document(str(src)).paragraphs}
    sample_first = _six_four("Example Clinic, 100 Sample Way, Suite 2", "FILED")
    sample_first["items"] = [SAMPLE, sample_first["items"][0]]
    filed, got = _revise(src, "In 6.4 add Sample Imaging, 22 Test Road, before the clinic.", Door(_reply(sample_first)))
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    after = {p.text: p for p in docx.Document(str(out)).paragraphs}
    assert etree.tostring(after[STAFF]._p) == before[STAFF]  # the office's paragraph is not rewritten
    assert after["Sample Imaging"].paragraph_format.left_indent is None
    assert after["(a) Sample Imaging, 22 Test Road"].paragraph_format.left_indent == Inches(0.5)


def test_a_new_lead_in_is_cloned_from_a_lead_in_paragraph_not_a_value(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx", staff=False)
    d = docx.Document(str(src))
    ps = d.paragraphs
    at = next(i for i, p in enumerate(ps) if p.text.startswith("RESPONSE TO FORM INTERROGATORY NO. 2.2"))
    lead = ps[at + 1].insert_paragraph_before("Responding party responds as follows:")
    lead.paragraph_format.left_indent = Inches(1.0)
    d.save(str(src))
    filed = revise_stage.read_filed(src)
    lead_id = filed.ids("2.2")[0]
    out = revise_stage.edits(filed, {"8.4": ["Responding party responds as follows.", "$4,000 per month"]})
    inserted = [e for e in out if isinstance(e, write_mod.Insert)]
    assert [e.like for e in inserted] == [lead_id]


# ---- 11: the lower items ---------------------------------------------------------------------------------------
def test_a_party_named_lead_in_reads_as_a_lead_in() -> None:
    assert checks.is_lead_in("Plaintiff responds as follows:") and checks.is_lead_in("Defendant responds as follows.")


def test_an_office_lead_in_inside_an_answer_is_the_offices() -> None:
    mid = "Responding party responds as follows."
    assert revise_stage.staff_lines(["(a) one", mid, "(b) two"], ["(a) one", "(b) two"]) == [mid]
    assert revise_stage.staff_lines([mid, "(a) one"], ["(a) one"]) == []  # the opening one is code's


def test_a_format_finding_leaves_nothing_in_the_delivery_dir(tmp_path: Path, monkeypatch) -> None:
    from jobs.demand import deliver
    from jobs.drafting.revise import set_units

    monkeypatch.setattr(set_units, "new_findings", lambda *_a: ["an invented finding"])
    run = _run(tmp_path, "In 8.4, she earned $4,000 a month.", Door(_reply(INCOME)))
    with pytest.raises(DraftingFailed, match="^format_check"):
        revise_hook._revise(run, _record())
    assert not (deliver.out_dir(run.data) / "Responses.docx").exists()


def test_a_refused_write_is_a_closed_hold(tmp_path: Path, monkeypatch) -> None:
    def refuse(*_a: Any) -> Any:
        raise write_mod.WriteRefused("no block p999 in the paper")

    monkeypatch.setattr(write_mod, "write", refuse)
    run = _run(tmp_path, "In 8.4, she earned $4,000 a month.", Door(_reply(INCOME)))
    with pytest.raises(DraftingFailed, match=r"^held_for_smd: region_change: .*p999"):
        revise_hook._revise(run, _record())


def test_saved_values_that_no_longer_lay_out_are_a_closed_hold(tmp_path: Path, monkeypatch) -> None:
    def fail(*_a: Any, **_k: Any) -> Any:
        raise answer_render.BodyCheckFailed([])

    monkeypatch.setattr(revise_stage, "response_lines", fail)
    with pytest.raises(revise_stage.Held, match="structure_change"):
        _revise(_filed(tmp_path / "filed.docx"), "In 8.4, she earned $4,000 a month.", Door())


def test_the_lane_saves_no_paper_template() -> None:
    assert "paper_template" not in inspect.getsource(lane_hook)
