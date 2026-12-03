"""One path, step 2: a firm's change to a filed set of responses is made IN the
filed file, every other part carried as filed, and filed as a new version; a
change code cannot make ends ``held_for_smd`` with one closed reason, nothing
filed (``paper/target.py``, ``paper/carry.py``).

Driven through the real ``ReviseSetRun`` with the firm-rules stage stood in for
(``test_drafting_revise_book``). "Carried as filed" is measured by the paper
reader's own fingerprints of each part (``paper/fingerprint.of_file``), so a
part that moved by one byte of Word XML fails. Every name, number and sentence
is invented.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import docx
from docx.oxml.ns import qn
from test_drafting_revise_book import (  # noqa: F401 - stage, world and _track are the pytest fixtures these tests use
    _SEATS,
    PRIVACY,
    _notes,
    _run,
    _sent,
    _track,
    stage,
    world,
)
from test_drafting_revise_set import LABELS, NAMES, SetSeat, text_of

from jobs.drafting.paper import fingerprint
from jobs.drafting.rulebook.types import Applied, StageResult

PROD = "requests_for_production"
COUNT = 20


def _answer(n: int) -> str:
    return f"Responding party answers item {n}. No documents exist."


#: The notes for the attorney a filed response may carry after its closing.
NOTES = ["NOTES FOR THE ATTORNEY", "Invented note: confirm the custodian before service."]


def _twenty(answers: dict[int, str] | None = None, tracked: int | None = None, notes: bool = False) -> bytes:
    """A filed production response of 20 requests. ``tracked``: that response's
    answer carries a Word tracked insertion not yet accepted; ``notes``: it
    ends with notes for the attorney."""
    d = docx.Document()
    d.add_paragraph("SUPERIOR COURT OF THE STATE OF EXAMPLE")
    d.add_paragraph("PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE")
    for n in range(1, COUNT + 1):
        d.add_paragraph().add_run(f"{LABELS['rfp']} NO. {n}:").bold = True
        d.add_paragraph(f"Produce every invented record about topic {n}.")
        d.add_paragraph().add_run(f"RESPONSE TO {LABELS['rfp']} NO. {n}:").bold = True
        p = d.add_paragraph((answers or {}).get(n, _answer(n)))
        if n == tracked:
            ins = p._p.makeelement(qn("w:ins"), {qn("w:id"): "1", qn("w:author"): "Example Staff"})
            run = p.add_run(" Staff added this.")._r
            p._p.remove(run)
            ins.append(run)
            p._p.append(ins)
    d.add_paragraph("DATED: December 1, 2026")
    d.add_paragraph("By: Example Lawyer, attorney for Plaintiff")
    for line in NOTES if notes else []:
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _seat(blob: bytes | None = None) -> SetSeat:
    return SetSeat({"file-rfp": (NAMES["rfp"], blob or _twenty())})


def _parts_changed(before: bytes, after: bytes) -> set[str]:
    a, b = fingerprint.of_file(before), fingerprint.of_file(after)
    assert a is not None and b is not None and set(a) == set(b)
    return {k for k in a if a[k] != b[k]}


def _swap_in(
    numbers: list[int], source: str, old: str = "No documents exist.", new: str = "No responsive documents exist."
):
    def plan(doc):
        md = doc.md
        for n in numbers:
            md = md.replace(f"answers item {n}. {old}", f"answers item {n}. {new}", 1)
        return StageResult(md=md, applied=tuple(Applied(source, str(n)) for n in numbers))

    return plan


def _render(jd: Path) -> dict:
    return json.loads((jd / "data" / "units" / "00" / "render.json").read_text())


# ---- what a change now gets --------------------------------------------------------------------
def test_a_stock_phrase_swapped_in_3_of_20_responses_leaves_the_other_17_byte_for_byte(world, stage) -> None:
    """FALSIFIER: rewrite the whole document and the 17 untouched responses'
    fingerprints move with it."""
    email = "For RFP Nos. 3, 8 and 15 use the plain no-documents phrase."
    item = {"quote": email[:-1], "numbers": ["3", "8", "15"], "set_type": "", "mode": "replace", "part": "answer"}  # fmt: skip
    stage.plans[PROD] = _swap_in([3, 8, 15], "email")
    v, client, jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "delivered", v.reason
    assert len(client.calls) == 1
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {"3", "8", "15"}
    rec = _render(jd)
    assert rec["changed"] == ["3", "8", "15"]
    assert rec["asks"] == {n: ["swap_stock_phrase"] for n in ("3", "8", "15")}


def test_an_objection_added_to_response_4_keeps_its_answer(world, stage) -> None:
    email = "For RFP No. 4 add a privacy objection."
    item = {"quote": email[:-1], "numbers": ["4"], "set_type": "", "mode": "add", "part": "objections"}
    stage.plans[PROD] = lambda doc: StageResult(
        md=doc.md.replace(_answer(4), f"{PRIVACY} {_answer(4)}", 1), applied=(Applied("email", "4"),)
    )
    v, _client, jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "delivered", v.reason
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {"4"}
    assert f"{PRIVACY} {_answer(4)}" in text_of(_sent(world, "file-rfp"))
    assert _render(jd)["asks"] == {"4": ["add_objection"]}


def test_an_added_objection_that_would_drop_the_answer_files_nothing(world, stage) -> None:
    """The add mode's invariant: every sentence the answer had survives.
    FALSIFIER: drop the mode check and the answer is filed away."""
    email = "For RFP No. 4 add a privacy objection."
    item = {"quote": email[:-1], "numbers": ["4"], "set_type": "", "mode": "add", "part": "objections"}
    stage.plans[PROD] = lambda doc: StageResult(
        md=doc.md.replace(_answer(4), PRIVACY, 1), applied=(Applied("email", "4"),)
    )
    v, _client, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("revise_layout_lost:"), v.reason
    assert "only adds" in v.reason and _SEATS["seat"].sent == []


def test_a_whole_document_rule_is_made_in_every_response_and_nothing_else(world, stage) -> None:
    stage.plans[PROD] = _swap_in(list(range(1, COUNT + 1)), "rule:wr-plain")
    v, client, _jd = _run(world, _seat())
    assert v.outcome == "delivered", v.reason
    assert len(client.calls) == 1  # the email read once; it states no instruction of its own
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {str(n) for n in range(1, COUNT + 1)}


def test_a_staff_edit_to_a_part_no_change_names_is_kept(world, stage, monkeypatch) -> None:
    """Staff saved the file while the change was made, answering No. 10 by
    hand; the change lands on No. 3 of THAT version and No. 10 is filed as
    staff wrote it."""
    from jobs.drafting.revise import set_run

    stage.plans[PROD] = _swap_in([3], "rule:wr-plain")
    staff = _twenty({10: "Staff wrote this answer by hand."})
    real = set_run.ReviseSetRun._manifest_set
    saved = {"n": 0}

    def manifest_then_save(self):
        real(self)
        if not saved["n"]:
            saved["n"] = 1
            _SEATS["seat"].staff_save("file-rfp", staff)

    monkeypatch.setattr(set_run.ReviseSetRun, "_manifest_set", manifest_then_save)
    v, _client, _jd = _run(world, _seat())
    assert v.outcome == "delivered", v.reason
    out = _sent(world, "file-rfp")
    assert _parts_changed(staff, out) == {"3"}
    assert "Staff wrote this answer by hand." in text_of(out)


def test_a_request_this_step_does_not_serve_ends_as_today(world, stage) -> None:
    """A change no standard change writes (an answer moved into a table) is
    SMD's as today, never a hold of this step's: ``revise_unchecked``."""
    email = "For RFP No. 2 move the answer into a table."
    item = {"quote": email[:-1], "numbers": ["2"], "set_type": "", "mode": "other"}
    v, _client, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("revise_unchecked:"), v.reason
    assert stage.seen == [] and _SEATS["seat"].sent == []


# ---- the one hold --------------------------------------------------------------------------------
def test_a_number_the_file_does_not_have_holds_structure_change(world, stage) -> None:
    """FALSIFIER: keep today's refusal and this ends revise_unchecked, never named as the file's shape."""
    email = "For RFP No. 25 add a privacy objection."
    item = {"quote": email[:-1], "numbers": ["25"], "set_type": "", "mode": "add", "part": "objections"}
    v, client, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: structure_change:"), v.reason
    assert v.reason.endswith("nothing was filed") and stage.seen == [] and _SEATS["seat"].sent == []
    assert len(client.calls) == 2  # the read and its one retry, both refused by code


def test_a_restated_request_other_than_served_holds_structure_change(world, stage, monkeypatch) -> None:
    from jobs.drafting.revise import set_units

    served = "\n".join(f"REQUEST NO. {n}: Produce every invented record about topic {n}." for n in range(1, COUNT + 1))
    served = served.replace("topic 4.", "topic four, as amended.")
    monkeypatch.setattr(set_units, "served_text", lambda records, name, st: served)
    email = "For RFP No. 4 add a privacy objection."
    item = {"quote": email[:-1], "numbers": ["4"], "set_type": "", "mode": "add", "part": "objections"}
    v, _client, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: structure_change:"), v.reason
    assert "request(s) 4 other than served" in v.reason and stage.seen == []


def test_a_change_to_a_fixed_part_holds_region_change(world, stage) -> None:
    email = "Please change the signature block to the new partner."
    item = {"quote": email[:-1], "numbers": [], "set_type": "", "mode": "other"}
    v, _client, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: region_change:"), v.reason
    assert stage.seen == [] and _SEATS["seat"].sent == []


def test_a_change_to_a_response_with_tracked_changes_holds_unread(world, stage) -> None:
    """FALSIFIER: write over the tracked insertion and the staff's pending edit is lost."""
    stage.plans[PROD] = _swap_in([3], "rule:wr-plain")
    v, _client, _jd = _run(world, _seat(_twenty(tracked=3)))
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert "tracked changes" in v.reason and _SEATS["seat"].sent == []


def _redated(blob: bytes) -> bytes:
    d = docx.Document(io.BytesIO(blob))
    p = next(p for p in d.paragraphs if p.text.startswith("DATED"))
    p.runs[0].text = "DATED: December 9, 2026"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---- the $0 rehearsal over past change requests -----------------------------------------------
def test_the_rehearsal_prints_endings_and_part_numbers_never_words(tmp_path: Path, capsys) -> None:
    from jobs.drafting.revise import onepath_rehearse

    words = "An invented answer only the key holds."
    cases = {"a-carry": _twenty({3: words}), "b-region": _redated(_twenty())}
    for name, key in cases.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "base.docx").write_bytes(_twenty())
        (tmp_path / name / "key.docx").write_bytes(key)
    assert onepath_rehearse.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    # The job's own proof, its own codes: a closing the key re-dated is refused as the job refuses it.
    assert "case 1: carry; responses changed: 3; other parts changed: none; region check: passes" in out
    assert "case 2: region_change; responses changed: none; other parts changed: closing; region check: held" in out
    assert "2 case(s): carry 1, region_change 1" in out and "region check: 1 of 2 pass" in out
    assert words not in out and "a-carry" not in out and "December" not in out


def test_tracked_changes_in_a_response_no_change_names_do_not_stop_it(world, stage) -> None:
    stage.plans[PROD] = _swap_in([3], "rule:wr-plain")
    blob = _twenty(tracked=12)
    v, _client, jd = _run(world, _seat(blob))
    assert v.outcome == "delivered", v.reason
    assert _parts_changed(blob, _sent(world, "file-rfp")) == {"3"}
    assert "Response 3" in _notes(jd)
