"""An attorney's change to a form interrogatory response the Operator filed:
made IN the filed file as it sits on the matter, only the touched responses'
own lines changed, a staff edit kept, every other paragraph the filed XML.
Every name, file, figure and sentence here is invented."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import paper_testkit as kit
import pytest
from lxml import etree

from jobs.drafting.forms import answer_render, answer_stage, catalog, policy, revise_hook, revise_stage, saved
from jobs.drafting.forms.answers import Answer, Cite, Item, Value
from jobs.drafting.outcome import DraftingFailed

from test_forms_answer_stage import POLICY, Door

EIGHTS = tuple(f"8.{k}" for k in range(1, 9))
CHECKED = ("2.2", "6.4", *EIGHTS, "9.1")
FILE = "records-a.pdf"
STAFF = "(a) Example Clinic, 100 Sample Way, Suite 2"


def _val(text: str, page: int, excerpt: str, file: str = FILE) -> Value:
    return Value(text, (Cite(file, page, excerpt),))


def _delivered() -> tuple[Answer, ...]:
    out = [
        Answer("2.2", "answered", (Item(None, {"": _val("June 1, 1980", 4, "born on June 1, 1980")}),)),
        Answer(
            "6.4",
            "answered",
            (
                Item(
                    "Example Clinic", {"a": _val("Example Clinic, 100 Sample Way", 1, "Example Clinic, 100 Sample Way")}
                ),
            ),
        ),
        *(Answer(n, "none") for n in EIGHTS),
        Answer("9.1", "none"),
    ]
    return tuple(out)


def _pol() -> Any:
    return policy.load_policy({policy.KEY: copy.deepcopy(POLICY)})


def _inp() -> answer_stage.Inputs:
    return answer_stage.Inputs(CHECKED, "Pat Example", False, (), [], "")


def _record(answers: tuple[Answer, ...] | None = None) -> dict[str, Any]:
    rec = saved.unit_record(
        label="Responses to Form Interrogatories, Set One",
        draft_name="Responses.docx",
        form="DISC-001",
        revision="Rev. January 1, 2024",
        inputs=_inp(),
        answers=answers or _delivered(),
        stats={},
    )
    return json.loads(json.dumps(rec))


def _filed(path: Path, staff: bool = True, repeat: bool = False) -> Path:
    """The delivered body laid out as the lane lays it out, in a Word file;
    ``staff``: the firm's office then added a suite to 6.4 (a)."""
    pol, cat = _pol(), catalog.load()
    body = answer_render.body(_delivered(), CHECKED, pol, answer_stage.effective_form(pol, _inp()), cat)
    doc = docx.Document()
    kit.caption(doc, "PLAINTIFF'S RESPONSES TO FORM INTERROGATORIES, SET ONE", "ONE", responding=True)
    paras = body.strip().split("\n\n")
    if repeat:
        paras += paras[:3]
    for para in paras:
        if para.startswith("**"):
            kit.bold(doc, para.strip("*"))
        else:
            doc.add_paragraph(STAFF if staff and para.startswith("(a) Example Clinic, 100 Sample Way") else para)
    doc.add_paragraph("Dated: an invented date")
    doc.add_paragraph("By: Alex Example")
    doc.save(str(path))
    return path


def _xml(path: Path) -> list[bytes]:
    return [etree.tostring(el) for el in docx.Document(str(path)).element.body]


def _reply(*answers: dict[str, Any]) -> dict[str, Any]:
    return {"answers": list(answers)}


def _none(*nums: str) -> list[dict[str, Any]]:
    return [{"number": n, "kind": "none"} for n in nums]


INCOME = {
    "number": "8.4",
    "kind": "answered",
    "items": [
        {"text": "$4,000 per month", "cites": [{"file": "ATTORNEY", "page": 1, "excerpt": "earned $4,000 a month"}]}
    ],
}


def _write(door: Door, cat: Any) -> revise_stage.Write:
    return lambda system, user, nums, stage: answer_stage.write_once(door, "m", system, user, nums, cat, stage)


_TOKEN = re.compile(r"(?<![\w$])(?<!\d\.)(\d{1,3}\.\d{1,2})(?!\.?\d)")


def aim(*pairs: tuple[str, str]) -> dict[str, Any]:
    """A scripted reply of the target call: (number, the attorney's words)."""
    return {"targets": [{"number": n, "quote": q} for n, q in pairs]}


def _plain_aim(change: str, keys: list[str]) -> dict[str, Any]:
    """The right reply for a change that names its responses plainly by number."""
    return aim(*((n, n) for n in dict.fromkeys(_TOKEN.findall(change)) if n in keys))


def find(change: str, keys: list[str], reply: dict[str, Any] | None = None) -> revise_stage.revise_targets.Found:
    return revise_stage.targets(
        change, keys, catalog.load(), lambda _s, _u: _plain_aim(change, keys) if reply is None else reply
    )


class Aimed:
    """The fake doorway with the target call answered by a scripted reply (the change's plain numbers by default)."""

    def __init__(self, door: Door, change: str, reply: dict[str, Any] | None = None) -> None:
        self.door, self.change, self.reply = door, change, reply
        self.aims: list[dict[str, Any]] = []

    @property
    def calls(self) -> list[dict[str, Any]]:
        return self.door.calls

    def call(self, stage: str, **kw: Any) -> Any:
        if stage != revise_stage.revise_targets.STAGE:
            return self.door.call(stage, **kw)
        self.aims.append(kw)
        keys = re.findall(r"(?m)^(\d{1,3}\.\d{1,2}) \(", kw["messages"][0]["content"])
        reply = _plain_aim(self.change, keys) if self.reply is None else self.reply
        return SimpleNamespace(text=json.dumps(reply))


def _revise(
    path: Path, change: str, door: Door, reply: dict[str, Any] | None = None
) -> tuple[revise_stage.Filed, revise_stage.Revised]:
    cat = catalog.load()
    filed = revise_stage.read_filed(path)
    found = find(change, filed.responses.keys, reply)
    got = revise_stage.revise(
        filed, _delivered(), change, _inp(), _pol(), _write(door, cat), cat, found.keys, found=found
    )
    return filed, got


# ---- the examples ---------------------------------------------------------------------------------------
def test_a_change_to_8_4_keeps_the_staff_edit_in_6_and_every_other_paragraph(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx")
    change = "In 8.4, she earned $4,000 a month."
    door = Door(_reply(INCOME))
    filed, got = _revise(src, change, door)
    assert len(door.calls) == 1 and got.calls == 1 and list(got.changed) == ["8.4"]
    assert "8.1 [" not in door.calls[0]["messages"][0]["content"]  # only the touched response is written
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    before, after = _xml(src), _xml(out)
    moved = {int(i[1:]) for i in filed.ids("8.4")}
    assert len(before) == len(after) and [k for k in range(len(before)) if before[k] != after[k]] == sorted(moved)
    back = revise_stage.read_filed(out)
    assert back.lines("8.4") == ["$4,000 per month"]
    assert STAFF in back.lines("6.4")  # the office's edit in section 6 is kept
    assert got.per_attorney == (("8.4", ""),)  # the attorney stated it


def test_the_8_series_touches_8_1_to_8_8_and_nothing_else(tmp_path: Path) -> None:
    filed = revise_stage.read_filed(_filed(tmp_path / "filed.docx"))
    keys = filed.responses.keys
    series = aim(*((n, "the 8 series") for n in EIGHTS))
    assert find("Please fill in the 8 series from the records.", keys, series).keys == EIGHTS
    six = aim(*((n, "Nos. 8.4 to 8.6") for n in ("8.4", "8.5", "8.6")))
    assert find("Nos. 8.4 to 8.6 need work.", keys, six).keys == ("8.4", "8.5", "8.6")
    assert find("She earned 12.50 an hour; fix 9.1.", keys).keys == ("9.1",)
    with pytest.raises(revise_stage.Held, match="names no response"):  # code never guesses "every response"
        find("The dates are wrong throughout.", keys, aim())
    door = Door(_reply(*_none("8.1", "8.2", "8.3"), INCOME, *_none("8.5", "8.6", "8.7", "8.8")))
    change = "Please fill in the 8 series; she earned $4,000 a month."
    _f, got = _revise(tmp_path / "filed.docx", change, door, aim(*((n, "the 8 series") for n in EIGHTS)))
    assert len(door.calls) == 1 and got.sections == ("8.0",) and list(got.changed) == ["8.4"]


def test_a_number_the_file_does_not_answer_holds_and_nothing_is_written(tmp_path: Path) -> None:
    door = Door()
    with pytest.raises(revise_stage.Held) as held:
        _revise(_filed(tmp_path / "filed.docx"), "Add an answer to 6.5.", door)
    assert held.value.reason == "structure_change" and "6.5" in held.value.why and door.calls == []
    with pytest.raises(revise_stage.Held, match="structure_change: .*No. 7.1, which the filed response"):
        _revise(tmp_path / "filed.docx", "Redo the 7 series.", door, aim(("7.1", "the 7 series")))


def test_a_form_response_file_that_does_not_read_holds(tmp_path: Path) -> None:
    with pytest.raises(revise_stage.Held) as held:
        revise_stage.read_filed(_filed(tmp_path / "filed.docx", repeat=True))
    assert held.value.reason == "unread"


# ---- the staff line, the repair, the hold -------------------------------------------------------------------
SAMPLE = {
    "name": "Sample Imaging",
    "parts": {"a": {"text": "Sample Imaging, 22 Test Road", "cites": [
        {"file": "ATTORNEY", "page": 1, "excerpt": "Sample Imaging, 22 Test Road"}]}},
}  # fmt: skip


def _six_four(clinic_text: str, clinic_file: str) -> dict[str, Any]:
    clinic = {"name": "Example Clinic", "parts": {"a": {"text": clinic_text, "cites": [
        {"file": clinic_file, "page": 1, "excerpt": clinic_text}]}}}  # fmt: skip
    return {"number": "6.4", "kind": "answered", "items": [clinic, SAMPLE]}


def test_a_touched_response_keeps_the_offices_line_after_one_repair(tmp_path: Path) -> None:
    src = _filed(tmp_path / "filed.docx")
    change = "In 6.4 add Sample Imaging, 22 Test Road."
    dropped = _six_four("Example Clinic, 100 Sample Way", FILE)
    kept = _six_four("Example Clinic, 100 Sample Way, Suite 2", "FILED")
    door = Door(_reply(dropped), _reply(kept))
    filed, got = _revise(src, change, door)
    assert len(door.calls) == 2 and "Suite 2" in door.calls[1]["messages"][0]["content"]
    assert got.kept == (("6.4", "a"),) and got.per_attorney == (("6.4", "a"),)
    lines = got.changed["6.4"]
    assert STAFF in lines and "(a) Sample Imaging, 22 Test Road" in lines
    out = tmp_path / "out.docx"
    revise_stage.place(filed, src, got.changed).save(out)
    assert revise_stage.read_filed(out).lines("6.4") == lines  # an extra line is a clone of the response's own


def test_a_section_still_wrong_after_its_repair_holds_over_cap(tmp_path: Path) -> None:
    dropped = _reply(_six_four("Example Clinic, 100 Sample Way", FILE))
    with pytest.raises(revise_stage.Held) as held:
        _revise(_filed(tmp_path / "filed.docx"), "In 6.4 add Sample Imaging, 22 Test Road.", Door(dropped, dropped))
    assert held.value.reason == "over_cap" and "Suite 2" in held.value.why


def test_a_quoted_office_line_is_the_attorneys_to_change(tmp_path: Path) -> None:
    change = 'In 6.4 replace "100 Sample Way, Suite 2" with 200 Sample Way.'
    reply = _reply(_six_four("Example Clinic, 200 Sample Way", "ATTORNEY"))
    reply["answers"][0]["items"][0]["parts"]["a"]["cites"][0]["excerpt"] = "200 Sample Way"
    _f, got = _revise(_filed(tmp_path / "filed.docx"), change, Door(reply))
    assert "(a) Example Clinic, 200 Sample Way" in got.changed["6.4"]


def test_an_unsupported_changed_value_is_the_no_information_sentence(tmp_path: Path) -> None:
    bad = {"number": "2.2", "kind": "answered", "items": [{"text": "June 2, 1980", "cites": [
        {"file": FILE, "page": 4, "excerpt": "born on June 2, 1980"}]}]}  # fmt: skip
    _f, got = _revise(_filed(tmp_path / "filed.docx"), "Fix 2.2.", Door(_reply(bad)))
    assert got.answers[0].kind == "no_information"


# ---- the revise job's path ------------------------------------------------------------------------------------
class _Run(SimpleNamespace):
    pass


def _run(tmp_path: Path, change: str, door: Door, cap: float = 10.0, reply: dict[str, Any] | None = None) -> Any:
    written: dict[str, Any] = {}
    data = tmp_path / "data"
    base = data / "base"
    base.mkdir(parents=True)
    _filed(base / "draft.docx")
    (base / "base.json").write_text(json.dumps({"filed": {"draft": "f" * 64}, "newer_than_delivery": True}))

    def atomic(name: str, text: str) -> None:
        written[name] = text

    return _Run(
        data=data,
        _base_dir=base,
        job=SimpleNamespace(request_text=change),
        doorway=Aimed(door, change, reply),
        firm=SimpleNamespace(
            data={policy.KEY: copy.deepcopy(POLICY), "budget": {"usd_per_million_chars": 3.0}}, model=lambda _k: "m"
        ),
        budget=SimpleNamespace(refresh=lambda: 0.0),
        limits=SimpleNamespace(cap_usd=cap),
        log=lambda _m: None,
        cls="discovery_response",
        revise={"prior_job_id": "01EXAMPLEJOB"},
        _file_entry=lambda role: {"name": "Responses.docx"} if role == "draft" else None,
        _fmt=lambda: {},
        _atomic=atomic,
        _write=lambda n, d: written.__setitem__(n, d),
        written=written,
    )


def test_the_job_files_the_changed_file_and_notes_that_pass_the_review(tmp_path: Path, monkeypatch) -> None:
    from jobs.drafting import review
    from jobs.demand import deliver
    from jobs.drafting.revise import set_units

    monkeypatch.setattr(set_units, "new_findings", lambda *_a: [])
    run = _run(tmp_path, "In 8.4, she earned $4,000 a month.", Door(_reply(INCOME)))
    revise_hook._revise(run, _record())
    out = deliver.out_dir(run.data) / "Responses.docx"
    assert revise_stage.read_filed(out).lines("8.4") == ["$4,000 per month"]
    notes = run.written["notes-final.md"]
    assert "Responses changed: 8.4." in notes and "as your office last saved it" in notes
    assert not [f for f in review._artifact_findings("discovery_response", [], notes) if "vocabulary" in str(f)]
    assert review._INTERNAL.search(notes) is None
    rec = json.loads(run.written["form-answers.json"])
    assert [a["number"] for a in rec["answers"]] == list(CHECKED) and rec["answers"][5]["kind"] == "answered"
    assert run.written[revise_hook.RECORD]["changed"] == ["8.4"]


def test_a_hold_files_nothing_and_says_why_for_smd(tmp_path: Path) -> None:
    from jobs.demand import deliver

    run = _run(tmp_path, "Add an answer to 6.5.", Door())
    with pytest.raises(DraftingFailed, match=r"^held_for_smd: structure_change: .*nothing was filed"):
        revise_hook._revise(run, _record())
    assert not (deliver.out_dir(run.data) / "Responses.docx").exists() and "notes-final.md" not in run.written
    run = _run(tmp_path / "b", "Redo the 8 series.", Door(), cap=0.4)
    with pytest.raises(DraftingFailed, match=r"^held_for_smd: over_cap: "):
        revise_hook._revise(run, _record())


def test_a_layout_only_change_or_a_hand_filed_draft_takes_the_revise_jobs_own_path(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    run = SimpleNamespace(
        data=data,
        job=SimpleNamespace(request_text="Please put each subpart on its own line."),
        _file_entry=lambda role: {"name": "Responses.docx"} if role == "draft" else None,
    )
    assert revise_hook.record_for(run) is None  # nothing copied: the revise job's own path runs
    assert saved.hand_to(tmp_path / "run", "01PRIOR", data) is False
    job_data = tmp_path / "prior" / "data" / "set-1"
    job_data.mkdir(parents=True)
    (job_data / saved.UNIT_FILE).write_text(json.dumps(_record()))
    assert saved.keep(tmp_path / "run", "01PRIOR", tmp_path / "prior" / "data") is True
    assert saved.hand_to(tmp_path / "run", "01PRIOR", data) is True
    assert revise_hook.record_for(run) is None  # layout alone: made in the file's elements by that path
    run.job.request_text = "In 8.4, she earned $4,000 a month."
    assert revise_hook.record_for(run)["draft_name"] == "Responses.docx"  # type: ignore[index]


def test_saved_values_round_trip() -> None:
    rec = _record()
    assert [saved.answer_to(a) for a in revise_stage.load_saved(rec)] == rec["answers"]
