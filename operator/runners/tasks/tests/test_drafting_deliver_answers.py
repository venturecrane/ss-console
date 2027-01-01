"""A hand-filed discovery response is recorded as delivered only when it answers
the numbers its served set asks (``filed_answers.check_answers``, 2026-12-02:
a hand-filed response went out one response short).

The check itself (``drafting/asked.py``) ships in the same release; it is
stood in here by a module that compares the numbered response headings with
the set's count. Every name, number and text is invented.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import types
from dataclasses import asdict
from pathlib import Path

import docx
import pytest

from tasks.drafting import deliver_by_smd as dbs, filed_answers as fa, served
from tasks.hand_delivery import Refused

from test_drafting_deliver_by_smd import _ended, _row, seat  # noqa: F401 - the real broker fixture, used as a test argument

HEAD = re.compile(r"RESPONSE TO SPECIAL INTERROGATORY NO\. (\d+)")
SET = served.ServedSet(
    set_type="special_interrogatories",
    set_number=1,
    propounding_party="Plaintiff Example Person",
    responding_party="Defendant Example Company",
    request_count=3,
    request_text="SPECIAL INTERROGATORY NO. 1:\nState a.\n\nSPECIAL INTERROGATORY NO. 2:\nState b.\n\n"
    "SPECIAL INTERROGATORY NO. 3:\nState c.",
    drafted_by=served.OPERATOR,
)


def _gaps(text: str, unit: dict) -> tuple[list[str], list[str]] | None:
    """The stand-in for ``asked.gaps``: (missing, unasked); None when the set's numbers are unknown."""
    if not unit.get("count"):
        return None
    want = {str(n) for n in unit.get("numbers") or range(1, int(unit["count"]) + 1)}
    got = set(HEAD.findall(text))
    return sorted(want - got, key=int), sorted(got - want, key=int)


def _problems(text: str, unit: dict) -> list[str]:
    """The stand-in for ``asked.problems``, in its own words (the real one, read 2026-12-02)."""
    g = _gaps(text, unit)
    if g is None:
        return ["the numbers this set asks are not known (a form set with no checked numbers): check it by hand"]
    return [f"no response to asked number {x}" for x in g[0]] + [
        f"a response to number {x}, which the served set does not ask" for x in g[1]
    ]


@pytest.fixture
def asked(monkeypatch):
    mod = types.SimpleNamespace(gaps=_gaps, problems=_problems)  # the module's two functions, stood in
    monkeypatch.setitem(sys.modules, "tasks.drafting.asked", mod)
    return mod


def _plan(task_dir: Path) -> None:
    data = task_dir / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / served.PLAN).write_text(json.dumps({"sets": [asdict(SET)]}), encoding="utf-8")
    units = [{"key": "set-1", "variant": SET.set_type, "label": "Special Interrogatories, Set One", "served": 0}]
    (data / "state.json").write_text(json.dumps({"units": units}), encoding="utf-8")


def _doc(path: Path, numbers: list[int]) -> dict:
    d = docx.Document()
    for n in numbers:
        d.add_paragraph(f"RESPONSE TO SPECIAL INTERROGATORY NO. {n}:")
        d.add_paragraph("Responding Party answers as follows.")
    d.save(str(path))
    raw = path.read_bytes()
    return {
        "file_id": f"file-{path.stem}",
        "name": "Responses to Special Interrogatories Set One.docx",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "role": "draft",
        "unit": "set-1",
        "path": str(path),
    }


def _record(*files: dict) -> dict:
    return {"folder_id": "folder-0101", "files": list(files)}


def test_a_response_one_answer_short_is_refused_naming_the_number_only(tmp_path, asked):
    _plan(tmp_path)
    with pytest.raises(Refused, match=r"no response to asked number 3; nothing was written") as got:
        fa.check_answers(tmp_path, _record(_doc(tmp_path / "short.docx", [1, 2])))
    assert "Responding Party" not in str(got.value)  # numbers only, never the document's text


def test_a_response_answering_every_number_asked_passes(tmp_path, asked):
    _plan(tmp_path)
    fa.check_answers(tmp_path, _record(_doc(tmp_path / "whole.docx", [1, 2, 3])))


def test_a_draft_must_name_its_served_set_and_its_filed_copy(tmp_path, asked):
    _plan(tmp_path)
    f = _doc(tmp_path / "whole.docx", [1, 2, 3])
    with pytest.raises(Refused, match="unit must name the served set"):
        fa.check_answers(tmp_path, _record({**f, "unit": ""}))
    with pytest.raises(Refused, match="path must be the local copy filed"):
        fa.check_answers(tmp_path, _record({k: v for k, v in f.items() if k != "path"}))
    with pytest.raises(Refused, match="sha256 differs"):
        fa.check_answers(tmp_path, _record({**f, "sha256": "c" * 64}))


def test_a_draft_answering_no_set_says_why_from_a_closed_list(tmp_path, asked):
    _plan(tmp_path)
    f = _doc(tmp_path / "whole.docx", [1, 2, 3])
    index = {**f, "file_id": "file-index", "name": "Index.docx", "unit": fa.NO_SET, "path": ""}
    with pytest.raises(Refused, match="needs none_reason, one of"):
        fa.check_answers(tmp_path, _record(f, index))  # "none" alone is a self-attested bypass
    with pytest.raises(Refused, match="needs none_reason"):
        fa.check_answers(tmp_path, _record(f, {**index, "none_reason": "summary"}))
    v = fa.check_answers(tmp_path, _record(f, {**index, "none_reason": "index"}))
    assert v == {"answers_checked": True, "unchecked": [], "why": ["Index.docx: answers no served set (index)"],
                 "no_set": {"Index.docx": "index"}}  # recorded with its reason, never refused  # fmt: skip
    with pytest.raises(Refused, match="needs none_note"):
        fa.check_answers(tmp_path, _record(f, {**index, "none_reason": "other"}))
    v = fa.check_answers(tmp_path, _record(f, {**index, "none_reason": "other", "none_note": "an invented memo"}))
    assert (
        v["answers_checked"] is False and v["unchecked"] == [fa.NONE_OTHER] and v["no_set"] == {"Index.docx": "other"}
    )
    assert v["why"] == ["Index.docx: not checked, it answers no served set (an invented memo)"]
    # "none" on every draft never drops a served set: the whole-task rule still asks for each one
    with pytest.raises(Refused, match=r"served set\(s\) \['set-1'\] have no draft in the record"):
        fa.check_answers(tmp_path, _record({**index, "none_reason": "index"}))


def test_no_served_plan_is_recorded_unchecked(tmp_path, asked):
    v = fa.check_answers(tmp_path, _record(_doc(tmp_path / "short.docx", [1, 2])))
    assert v["answers_checked"] is False and v["unchecked"] == [fa.NO_PLAN]
    assert fa.answers_line(v).startswith("ANSWERS NOT CHECKED (no_served_plan): no draft was checked")


def test_a_seat_that_cannot_load_the_check_refuses_every_filing(tmp_path, monkeypatch):
    """No fallback: the check ships in the same release, so its absence is a refusal, plan or no plan."""
    monkeypatch.setitem(sys.modules, "tasks.drafting.asked", None)  # importing it now fails
    short = _record(_doc(tmp_path / "short.docx", [1, 2]))
    with pytest.raises(Refused, match="answer check .* cannot be loaded"):
        fa.check_answers(tmp_path, short)
    _plan(tmp_path)
    with pytest.raises(Refused, match="cannot be loaded"):
        fa.check_answers(tmp_path, short)


def test_responses_inside_a_table_are_read(tmp_path, asked):
    """A response laid out in a table is still an answer (a body-only read refused it falsely)."""
    _plan(tmp_path)
    d = docx.Document()
    d.add_paragraph("RESPONSE TO SPECIAL INTERROGATORY NO. 1:")
    table = d.add_table(rows=2, cols=1)
    table.cell(0, 0).text = "RESPONSE TO SPECIAL INTERROGATORY NO. 2:"
    table.cell(1, 0).text = "RESPONSE TO SPECIAL INTERROGATORY NO. 3:"
    path = tmp_path / "table.docx"
    d.save(str(path))
    raw = path.read_bytes()
    f = {"file_id": "f", "name": "T.docx", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
         "role": "draft", "unit": "set-1", "path": str(path)}  # fmt: skip
    assert fa.check_answers(tmp_path, _record(f))["answers_checked"] is True


def test_a_hand_delivery_one_response_short_is_never_recorded(seat, asked):
    """Wired: ``plan`` (the dry run and the live run both) refuses before any write."""
    broker, _client, work_kind, _db, _queue = seat
    jid = _ended(seat, "stopped")
    _plan(work_kind.task_dir(jid))
    short = _record(_doc(work_kind.task_dir(jid) / "short.docx", [1, 2]))
    with pytest.raises(Refused, match="no response to asked number 3"):
        dbs.plan(work_kind, jid, short, quiet=False)
    assert _row(broker, jid)["state"] == "failed"
    whole = _record(_doc(work_kind.task_dir(jid) / "whole.docx", [1, 2, 3]))
    p = dbs.plan(work_kind, jid, whole, quiet=False)
    assert fa.answers_line(p["answers"]) == "ANSWERS: checked against the served sets"
    dbs.apply(work_kind, p)
    row = _row(broker, jid)
    assert row["state"] == "delivered"
    assert json.loads(row["delivery_json"])["answers"] == {"answers_checked": True, "unchecked": []}


def test_an_unchecked_hand_delivery_says_so_in_the_record_row_and_on_every_run(
    seat, asked, monkeypatch, capsys, tmp_path
):
    """No served plan: recorded, and the row and the line printed on the dry and the live run say so."""
    broker, _client, work_kind, _db, _queue = seat
    jid = _ended(seat, "stopped")
    rec = tmp_path / "record.json"
    rec.write_text(json.dumps(_record(_doc(work_kind.task_dir(jid) / "w.docx", [1, 2, 3]))))
    monkeypatch.setattr(dbs.daemon_mod, "build", lambda: None)
    monkeypatch.setattr(dbs.drafting_work_kind, "build_work_kind", lambda _d: work_kind)
    assert dbs.main([jid, str(rec), "--by", "pat", "--dry-run"]) == 0
    out = capsys.readouterr().out
    digest = json.loads(out[: out.rindex("}") + 1])["digest"]
    assert out.rstrip().splitlines()[-1].startswith("ANSWERS NOT CHECKED (no_served_plan): ")
    assert dbs.main([jid, str(rec), "--by", "pat", "--confirm", digest]) == 0
    assert capsys.readouterr().out.rstrip().splitlines()[-1].startswith("ANSWERS NOT CHECKED (no_served_plan)")
    stored = json.loads(_row(broker, jid)["delivery_json"])["answers"]
    assert stored == {"answers_checked": False, "unchecked": [fa.NO_PLAN]}


def test_an_owed_set_recorded_on_a_delivered_task_runs_the_same_check(seat, asked):
    """The second hand-filing path (``served_deliver.plan_set``) checks before anything else."""
    _broker, _client, work_kind, _db, _queue = seat
    jid = _ended(seat, "failed")
    _plan(work_kind.task_dir(jid))
    short = _record(_doc(work_kind.task_dir(jid) / "short.docx", [1, 2]))
    with pytest.raises(Refused, match="no response to asked number 3"):
        dbs.plan_set(work_kind, jid, short, "Responses to Special Interrogatories, Set One", quiet=True)


def _unknown(monkeypatch, set_type: str) -> None:
    monkeypatch.setattr(fa, "_served_review", lambda task_dir: {"set-1": {"set_type": set_type}})


def test_a_set_whose_asked_numbers_are_unknown_is_recorded_unchecked(tmp_path, asked, monkeypatch):
    _unknown(monkeypatch, "special_interrogatories")
    v = fa.check_answers(tmp_path, _record(_doc(tmp_path / "s.docx", [1])))
    assert v["answers_checked"] is False and v["unchecked"] == [fa.ASKED_UNKNOWN]
    assert v["why"] == ["Responses to Special Interrogatories Set One.docx: not checked, the numbers served set "
                        "set-1 asks are not known"]  # fmt: skip


def test_a_form_set_with_no_checked_boxes_needs_smds_reason(tmp_path, asked, monkeypatch):
    """Last week's miss: a form set with nothing to count against is never waved through."""
    _unknown(monkeypatch, fa.FORM_SET)
    rec = _record(_doc(tmp_path / "form.docx", [1]))
    with pytest.raises(Refused, match="form interrogatory set with no checked boxes on record.*--unchecked-reason"):
        fa.check_answers(tmp_path, rec)
    v = fa.check_answers(tmp_path, rec, unchecked_reason="checked boxes 1 to 17 by hand against the form")
    assert v["answers_checked"] is False and v["unchecked"] == [fa.ASKED_UNKNOWN]
    assert v["unchecked_reason"] == "checked boxes 1 to 17 by hand against the form"  # the record keeps it


def _two_sets(task_dir: Path) -> None:
    data = task_dir / "data"
    data.mkdir(parents=True, exist_ok=True)
    second = served.ServedSet(**{**asdict(SET), "set_number": 2})
    (data / served.PLAN).write_text(json.dumps({"sets": [asdict(SET), asdict(second)]}), encoding="utf-8")
    units = [
        {"key": "set-1", "variant": SET.set_type, "label": "Special Interrogatories, Set One", "served": 0},
        {"key": "set-2", "variant": SET.set_type, "label": "Special Interrogatories, Set Two", "served": 1},
    ]
    (data / "state.json").write_text(json.dumps({"units": units}), encoding="utf-8")


def test_every_served_set_of_a_task_is_filed_or_named_not_filed(tmp_path, asked):
    """Several sets: recording one never passes the task with another silently dropped."""
    _two_sets(tmp_path)
    one = _doc(tmp_path / "one.docx", [1, 2, 3])
    with pytest.raises(Refused, match=r"served set\(s\) \['set-2'\] have no draft in the record"):
        fa.check_answers(tmp_path, _record(one))
    with pytest.raises(Refused, match="each entry names a served set"):
        fa.check_answers(tmp_path, {**_record(one), "not_filed": [{"unit": "set-2", "reason": "forgot"}]})
    with pytest.raises(Refused, match="which a draft in the record answers"):
        fa.check_answers(tmp_path, {**_record(one), "not_filed": [{"unit": "set-1", "reason": "withdrawn"}]})
    v = fa.check_answers(tmp_path, {**_record(one), "not_filed": [{"unit": "set-2", "reason": "withdrawn"}]})
    assert v["answers_checked"] is True and v["not_filed"] == {"set-2": "withdrawn"}
    two = {**_doc(tmp_path / "two.docx", [1, 2, 3]), "file_id": "file-two", "unit": "set-2"}
    assert fa.check_answers(tmp_path, _record(one, two))["answers_checked"] is True
    # one owed set recorded on its own (``--set``) is never asked for the others
    assert fa.check_answers(tmp_path, _record(one), whole_task=False)["answers_checked"] is True
