"""The finisher's daemon half (drafting/finisher/finish.py, filing.py, serve.py):
the inputs it hands the agent, and an accepted revision filed, recorded and
replied to as the lane delivers one; every refusal files nothing and sends
nothing.

Lifecycle cells (the drafting lane's lifecycle evidence is these fakes and the
host-matrix goldens; ``lifecycle_matrix.py`` is the chronology's):

* failed  + accepted rows          -> running -> delivered, proof first, DELIVER wake pending
* held    + accepted rows          -> failed -> running -> delivered
* failed  + filing compare-and-stop -> running -> failed ``finisher_unfiled`` (nothing sent)
* failed  + no read-back           -> running -> failed ``finisher_partial`` (a version sent)
* any     + refused rows / base moved / reader refused -> no record, no file, no wake

The crash matrix (every write point, then one recovery) is ``test_finisher_flight.py``.

Every name, matter, date and figure is invented; no test makes a network call.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import pytest

from bin.lib import work_health_drafting as triage
from jobs.drafting import endings
from jobs.drafting.finisher import asks, filing, finish, serve
from jobs.drafting.outcome import DraftingFailed, DraftingHold
from jobs.drafting.revise import numbers as revise_numbers

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
FOLDER = "folder-1"
REQUEST = "In No. 2, please change routine to brief.\nRemove the reservation sentence in No. 3."
JOB = "01JOBFINISHER0000000000000"
PRIOR = "01JOBPRIOR00000000000000000"
DRAFT_NAME = "Example Responses.docx"
NOTES_NAME = "Example Notes.docx"


def _docx(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BASE = _docx(
    [
        "EXAMPLE RESPONSES",
        "The responding party states that the visit was routine.",
        "The responding party reserves every objection stated above.",
    ]
)
NOTES = _docx(["Notes for the example draft.", "Every response was read against the example file."])


class Seat:
    """Smokeball as the finisher sees it: files by id, each its current version."""

    def __init__(self) -> None:
        self.blobs = {"D1": BASE, "N1": NOTES}
        self.version = {"D1": 1, "N1": 1}
        self.names = {"D1": DRAFT_NAME, "N1": NOTES_NAME}
        self.sent: list[str] = []
        self.lost = False  # a version that never reads back

    def file_meta(self, matter: str, fid: str) -> dict[str, Any]:
        stem, ext = self.names[fid].rsplit(".", 1)
        return {
            "versionId": f"v{self.version[fid]}",
            "dateModified": f"2026-11-30T10:0{self.version[fid]}:00Z",
            "sizeBytes": len(self.blobs[fid]),
            "isDeleted": False,
            "folder": {"id": FOLDER},
            "name": stem,
            "fileExtension": f".{ext}",
        }

    def mint(self, matter: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"url": f"mem://{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.blobs[url.split("//", 1)[1]])
        return dest.stat().st_size

    def add_file_version(self, matter: str, fid: str, data: bytes, *, expected_version: str, **kw: Any) -> dict:
        assert expected_version == f"v{self.version[fid]}"
        self.sent.append(fid)
        if not self.lost:
            self.blobs[fid] = data
            self.version[fid] += 1
        return {}

    def save_by_hand(self, fid: str, data: bytes) -> None:
        self.blobs[fid] = data
        self.version[fid] += 1


class Client:
    def __init__(self, order: list[str]) -> None:
        self.calls: list[dict[str, Any]] = []
        self.order = order

    def _request(self, req: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(req)
        self.order.append(req["action"])
        if req["action"] == "drafting_job_status":
            return {"jobs": []}
        if req["action"] == "delivery_reply_status":
            return {"replies": []}
        return {"ok": True}


class Broker:
    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row
        self.order: list[str] = []
        self.client = Client(self.order)
        self.records: list[tuple[str, dict[str, Any]]] = []

    def status(self, job_id: str) -> dict[str, Any] | None:
        return dict(self.row) if job_id == JOB else None

    def record(self, job_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        self.records.append((state, fields))
        self.order.append(f"record:{state}")
        self.row = {**self.row, "state": state, "reason": fields.get("reason")}
        return {"ok": True}


class Lane:
    LANE = "drafting"

    def __init__(self, root: Path, row: dict[str, Any], daemon_state: str = "failed") -> None:
        self.jobs = root / "jobs"
        self.queue = root / "queue"
        self.queue.mkdir(parents=True)
        self.broker = Broker(row)
        self.states = {JOB: {"state": daemon_state, "wake": {"pending": False, "task": "Outcome: failed."}}}
        self.inputs_dir = None

    def job_dir(self, job_id: str) -> Path:
        return self.jobs / job_id

    def _daemon_state(self, job_id: str) -> dict[str, Any]:
        return self.states.get(job_id, {})

    def _write_state(self, job_id: str, **fields: Any) -> dict[str, Any]:
        self.states.setdefault(job_id, {}).update(fields)
        return self.states[job_id]

    def clock(self) -> float:
        return 1_000.0

    def flight_guard(self, job_id: str) -> Any:  # the drafting lane's hook (drafting_lane.py)
        from jobs.drafting.finisher import flight

        return flight.guard(self, job_id)

    def _compose_wake(self, job_id: str, state: str, fields: dict[str, Any]) -> str:
        return f"Run DELIVER for drafting job {job_id}.\nOutcome: {state}.\nFiles: {len(fields['files'])}."


def _envelope(notes: bool = True) -> dict[str, Any]:
    files = [{"role": "draft", "file_id": "D1", "name": DRAFT_NAME, "sha256": hashlib.sha256(BASE).hexdigest()}]
    if notes:
        files.append({"role": "attorney_notes", "file_id": "N1", "name": NOTES_NAME, "sha256": "x"})
    return {
        "document_class": "discovery_response",
        "requester": "pat@example.test",
        "message_ref": "<r1@mail.example.test>",
        "request_text": REQUEST,
        "matter_id": MATTER,
        "matter_number": "900201",
        "revise": {"prior_job_id": PRIOR, "folder_id": FOLDER, "files": files},
    }


@pytest.fixture
def world(tmp_path: Path) -> tuple[Lane, Seat]:
    row = {"id": JOB, "state": "failed", "reason": "revise_unchecked: the checklist was refused", "cents": 120}
    lane = Lane(tmp_path, row)
    jd = lane.job_dir(JOB)
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps(_envelope()), encoding="utf-8")
    data = lane.job_dir(PRIOR) / "data"
    (data / "text").mkdir(parents=True)
    (data / "text" / "ex1.txt").write_text("Exampletown Clinic billed $412.50 for the visit.", encoding="utf-8")
    row1 = {"name": "EX-1 Example Ledger.pdf", "text_path": str(data / "text" / "ex1.txt")}
    (data / "extracted.jsonl").write_text(json.dumps(row1) + "\n", encoding="utf-8")
    return lane, Seat()


#: The reader's model, faked: every ask read as met, the residue asks nothing.
MET = json.dumps(
    {
        "asks": [{"i": i, "met": True, "why": "done"} for i in range(1, 9)],
        "residue_instruction": False,
        "residue_why": "",
    }
)


def reader(answer: str = MET) -> Any:
    return lambda _d, _j: lambda stage, system, user, max_tokens: answer


def lane_passes(*_a: Any) -> list[Any]:
    """The lane's checks stood in for: these tests are the filing's; the lane's
    checks are ``test_finisher_lane.py``'s, run there on numbered responses."""
    return []


def preflight_passes(*_a: Any) -> Any:
    """The lane's preflight stood in for, as ``lane_passes`` is: the base read
    as one invented set with responses 1 to 9 (``asks.docs_of`` reads it)."""
    numbers = {str(n): n for n in range(1, 10)}
    return SimpleNamespace(set_type="special_interrogatories", doc=SimpleNamespace(by_number=lambda: numbers))


def item(quote: str, numbers: list[str], mode: str = "replace", part: str = "answer") -> dict[str, Any]:
    """One change in the revise lane's reading shape (``revise/instructions.py``)."""
    return {"quote": quote, "numbers": numbers, "set_type": "", "mode": mode, "part": part, "grounds": []}


def _email(user: str) -> str:
    """The email the reading's prompt carries (``instructions.user``)."""
    return user.split("THE ATTORNEY'S EMAIL:\n", 1)[1].split("\n\nTHE DOCUMENTS IT MAY CHANGE:", 1)[0]


def reading(items: list[dict[str, Any]] | None = None, calls: list[str] | None = None) -> Any:
    """The revise lane's reading model, faked (``finish.reading_for``): one call
    for the whole email; each own line naming a response one change, its
    numbers the ones it names, unless ``items`` gives the answer. ``calls``
    gets each call's stage."""

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        if calls is not None:
            calls.append(stage)
        if items is not None:
            return json.dumps({"items": items})
        got = []
        for line in asks.own_lines(_email(user)):
            nums = [n for _at, _e, ns in revise_numbers.mentions(line) for n in ns]
            if nums:
                got.append(item(line, nums, "remove" if line.startswith("Remove") else "replace"))
        return json.dumps({"items": got})

    return lambda _d, _j: asks.Reading(None, ask)


def _kw(seat: Seat) -> dict[str, Any]:
    return {
        "seat_factory": lambda: seat,
        "firm_name": lambda: "Example Firm",
        "ask_factory": reader(),
        "read_factory": reading(),
        "preflight_fn": preflight_passes,
        "lane_check_fn": lane_passes,
    }


#: The asks code fixes from REQUEST (the whole of each line, as ``reading`` answers).
ASKS = [
    {"i": 1, "quote": "In No. 2, please change routine to brief.", "line": 1, "numbers": ["2"]},
    {"i": 2, "quote": "Remove the reservation sentence in No. 3.", "line": 2, "numbers": ["3"]},
]
ROWS = [
    {"ask": 1, "region": "block:2", "old": "routine", "new": "brief"},
    {
        "ask": 2,
        "op": "delete",
        "region": "block:3",
        "old": "The responding party reserves every objection stated above.",
    },
]


def _fin(lane: Lane, seat: Seat, rows: Any = None, **kw: Any) -> dict[str, Any]:
    return finish.finish(lane, JOB, ROWS if rows is None else rows, **_fkw(seat, **kw))


def _fkw(seat: Seat, **kw: Any) -> dict[str, Any]:
    """``_kw`` as ``serve`` hands it to ``finish`` (``serve.FINISH_KW``)."""
    return {k: v for k, v in {**_kw(seat), **kw}.items() if k in serve.FINISH_KW}


# ---- inputs --------------------------------------------------------------------------------
def test_inputs_hand_the_agent_everything_it_reads(world: Any) -> None:
    lane, seat = world
    got = finish.inputs(lane, JOB, **_kw(seat))
    assert got["ok"] and got["kind"] == "revise_discovery_response" and got["request_text"] == REQUEST
    assert got["asks"] == [{k: v for k, v in a.items() if k != "line"} for a in ASKS]
    assert got["blocks"][1] == {"n": 2, "text": "The responding party states that the visit was routine."}
    assert got["sources"] == [
        {"file": "EX-1 Example Ledger.pdf", "text": "Exampletown Clinic billed $412.50 for the visit."}
    ]
    import base64

    assert base64.b64decode(got["base"]["docx_b64"]) == BASE and got["base"]["name"] == DRAFT_NAME
    kept = json.loads((lane.job_dir(JOB) / "finisher" / "inputs.json").read_text())
    assert kept["sha256"] == hashlib.sha256(BASE).hexdigest() and kept["versionId"] == "v1"
    # The asks are frozen beside the base, tied to its sha and to the email's own words.
    assert kept["asks"]["list"] == ASKS and kept["asks"]["base_sha256"] == kept["sha256"]


@pytest.mark.parametrize(
    "row,error",
    [
        ({"state": "running", "reason": None}, "not_eligible"),
        ({"state": "delivered", "reason": None}, "already_delivered"),
        ({"state": "held", "reason": "revise_unchanged: nothing would change"}, "not_eligible"),
        ({"state": "failed", "reason": "stopped_by_smd: by hand"}, "not_eligible"),
        ({"state": "running", "reason": "revise_unchecked: the checklist was refused"}, "not_eligible"),
    ],
)
def test_inputs_refuse_a_job_the_finisher_may_not_touch(world: Any, row: dict[str, Any], error: str) -> None:
    lane, seat = world
    lane.broker.row.update(row)
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == error


def test_a_queued_job_is_not_finished(world: Any) -> None:
    lane, seat = world
    (lane.queue / f".resume-{JOB}.json").write_text("{}")
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == "not_eligible"


def test_a_draft_job_with_nothing_filed_has_no_base(world: Any) -> None:
    lane, seat = world
    env = {k: v for k, v in _envelope().items() if k != "revise"}
    (lane.job_dir(JOB) / "envelope.json").write_text(json.dumps(env))
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == "no_filed_base"


def test_the_eligible_codes_are_the_triage_classes_smd_finishes() -> None:
    classes = {triage.TRIAGE[c] for c in endings.ENDINGS if finish.eligible_code(c)}
    assert classes == {"smd_resume", "smd_fix", "smd_hand", "smd_check", "smd_request", "finisher_unfiled"}
    assert not finish.eligible_code("revise_unchanged") and not finish.eligible_code("phrase_missing")
    # A version already on the matter is never finished again (MUTATION: drop the PARTIAL test).
    assert not finish.eligible_code("finisher_partial") and finish.eligible_code("finisher_unfiled")


# ---- finish --------------------------------------------------------------------------------
def test_accepted_rows_are_filed_recorded_and_replied_to(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat)
    assert got["ok"] and got["accepted"] and got["filed"], got
    assert seat.sent == ["D1", "N1"] and seat.version == {"D1": 2, "N1": 2}
    texts = [p.text for p in docx.Document(io.BytesIO(seat.blobs["D1"])).paragraphs]
    assert texts == ["EXAMPLE RESPONSES", "The responding party states that the visit was brief."]
    notes = "\n".join(p.text for p in docx.Document(io.BytesIO(seat.blobs["N1"])).paragraphs)
    assert "Notes for the example draft." in notes and "each new value is listed below" in notes.lower()
    # V1: each line of the email, what was done by block; never "met" or "verified" (code did not judge it).
    nd = docx.Document(io.BytesIO(seat.blobs["N1"]))
    cells = " ".join(c.text for t in nd.tables for r in t.rows for c in r.cells)
    assert "please change routine to brief" in cells and "Edited (block 2)" in cells and "Edited (block 3)" in cells
    assert not any(w in (cells + notes).lower() for w in ("measured", "verified", " met "))
    # V3: the removed paragraph by its first words.
    assert 'Removed block 3, which began: "The responding party reserves every objection' in notes
    assert not (lane.job_dir(JOB) / "finisher" / "flight.json").exists()  # the flight goes with the delivery
    # The job in hand (running) before anything is filed; then the proof before the
    # delivered record, then the DELIVER wake: the lane's own order.
    proof = [c for c in lane.broker.client.calls if c["action"] == "delivery_proof_record"]
    assert len(proof) == 1 and proof[0]["review"] == "code_only"
    assert [s for s, _f in lane.broker.records] == ["running", "delivered"]
    writes = [o for o in lane.broker.order if o.startswith("record:") or o == "delivery_proof_record"]
    assert writes == ["record:running", "delivery_proof_record", "record:delivered"]
    delivered = lane.broker.records[-1][1]
    assert delivered["finished_by"] == "operator" and delivered["folder_id"] == FOLDER
    assert [f["role"] for f in delivered["delivery"]["files"]] == ["draft", "attorney_notes"]
    st = lane.states[JOB]
    assert st["state"] == "delivered" and st["wake"]["pending"] and "Outcome: delivered." in st["wake"]["task"]


def test_a_held_job_moves_to_failed_first(world: Any) -> None:
    lane, seat = world
    lane.broker.row.update(state="held", reason="request_incomplete: no kind named")
    # The job's earlier hold wake was already consumed (its reply went out).
    lane.states[JOB].update(state="held", wake={"pending": False, "task": "Outcome: held."})
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat)
    assert got["filed"], got
    assert [s for s, _f in lane.broker.records] == ["failed", "running", "delivered"]
    # The daemon's half: a fresh pending wake for the delivery, after the job's
    # earlier one. The reply plugin's half (it sends a second wake's reply for
    # the same job) is the reply plugin's own test, in PR #4272.
    wake = lane.states[JOB]["wake"]
    assert wake["pending"] and "Outcome: delivered." in wake["task"] and wake["attempts"] == 0


@pytest.mark.parametrize(
    "rows,asks",
    [
        ([ROWS[0], {"ask": 2, "none": "the reservation sentence is required by the firm's standard"}], None),
        (ROWS, ASKS),
        ({"asks": ASKS, "rows": ROWS}, None),
    ],
)
def test_an_old_shape_submission_is_malformed(world: Any, rows: Any, asks: Any) -> None:
    """The agent no longer declares an ask needs no change, nor submits asks of
    its own. MUTATION: take the submission's asks and a no-number ask the
    agent declared would never be questioned (second review of #4351)."""
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    got = finish.finish(lane, JOB, rows, asks=asks, **_fkw(seat))
    assert got["ok"] and not got["accepted"] and "edit_malformed" in {r["code"] for r in got["reasons"]}, got
    assert seat.sent == [] and lane.broker.records == []


def test_refused_rows_file_nothing_and_send_nothing(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat, ROWS[:1])
    assert got == {"ok": True, "accepted": False, "reasons": [got["reasons"][0]]}
    assert got["reasons"][0]["code"] == "ask_uncovered"
    assert seat.sent == [] and lane.broker.records == [] and not lane.states[JOB]["wake"]["pending"]


def test_a_file_saved_after_inputs_is_base_changed(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    seat.save_by_hand("D1", _docx(["EXAMPLE RESPONSES", "Saved by hand since."]))
    got = _fin(lane, seat)
    assert not got["accepted"] and [r["code"] for r in got["reasons"]] == ["base_changed"]
    assert seat.sent == [] and lane.broker.records == []


def test_finish_before_inputs_is_refused(world: Any) -> None:
    lane, seat = world
    with pytest.raises(finish.Stop) as exc:
        _fin(lane, seat)
    assert exc.value.error == "inputs_first"


@pytest.mark.parametrize(
    "raised",
    [
        DraftingHold("filing_refused: the filed draft changed after the revision read it"),
        DraftingFailed("stage_unfinished: file: a new version did not read back"),
        RuntimeError("the vendor dropped the connection"),
    ],
)
def test_a_filing_that_sent_nothing_is_unfiled_and_hands_the_job_back(
    world: Any, monkeypatch: pytest.MonkeyPatch, raised: Exception
) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))

    def boom(*a: Any, **k: Any) -> Any:
        raise raised

    monkeypatch.setattr(filing.versions, "file_versions", boom)
    got = _fin(lane, seat)
    assert got == {"ok": True, "accepted": True, "filed": False, "reason": "finisher_unfiled"}
    assert [s for s, _f in lane.broker.records] == ["running", "failed"]
    assert lane.broker.records[-1][1]["reason"].startswith("finisher_unfiled: ")
    assert not [c for c in lane.broker.client.calls if c["action"] == "delivery_proof_record"]
    assert not (lane.job_dir(JOB) / "finisher" / "flight.json").exists()
    assert triage.TRIAGE["finisher_unfiled"] == "finisher_unfiled" and finish.eligible_code("finisher_unfiled")


def test_a_version_sent_that_never_reads_back_is_partial(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: label every filing failure ``finisher_unfiled`` and triage says "run again" (a second filing)."""
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    seat.lost = True
    monkeypatch.setattr(filing.versions, "PAUSE_SECONDS", 0)
    real = filing.versions.file_versions
    monkeypatch.setattr(filing.versions, "file_versions", lambda *a, **k: real(*a, **{**k, "tries": 2, "pause": 0}))
    got = _fin(lane, seat)
    assert got["reason"] == "finisher_partial" and seat.sent == ["D1"]
    assert lane.broker.records[-1][1]["reason"].startswith("finisher_partial: ")
    assert (lane.job_dir(JOB) / "finisher" / "flight.json").exists()  # kept for drafting_job_finish_resume
    assert "drafting_job_finish_resume" in triage.next_step("drafting", "finisher_partial")


def test_a_base_changed_on_disk_since_inputs_is_read_again(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    (lane.job_dir(JOB) / "finisher" / "base.docx").write_bytes(b"not the base")
    with pytest.raises(finish.Stop) as exc:
        _fin(lane, seat)
    assert exc.value.error == "inputs_first" and seat.sent == []


# ---- serve: markers, once per (job, edits) ---------------------------------------------------
def _marker(lane: Lane, req: dict[str, Any]) -> None:
    (lane.queue / f"{serve.MARKER_PREFIX}{JOB}-{req['key']}.json").write_text(json.dumps(req))


def _answer(lane: Lane, key: str) -> dict[str, Any]:
    return json.loads((lane.queue / f"{serve.ANSWER_PREFIX}{JOB}-{key}.json").read_text())


def _inline(fn: Any, args: tuple) -> None:
    fn(*args)


def test_markers_are_answered_and_a_repeat_gets_the_kept_answer(world: Any) -> None:
    lane, seat = world
    _marker(lane, {"op": "inputs", "job_id": JOB, "key": "k-in"})
    assert serve.take(lane, spawn=_inline, **_kw(seat)) == [JOB]
    assert _answer(lane, "k-in")["ok"]
    key = finish.key_of(JOB, ROWS)
    _marker(lane, {"op": "finish", "job_id": JOB, "key": key, "edits": ROWS})
    serve.take(lane, spawn=_inline, **_kw(seat))
    first = _answer(lane, key)
    assert first["filed"] and seat.sent == ["D1", "N1"]
    _marker(lane, {"op": "finish", "job_id": JOB, "key": key, "edits": ROWS})
    serve.take(lane, spawn=_inline, **_kw(seat))
    assert _answer(lane, key) == first and seat.sent == ["D1", "N1"]  # nothing filed twice


def test_a_second_finish_while_one_runs_is_underway(world: Any) -> None:
    lane, seat = world
    later: list[Any] = []
    _marker(lane, {"op": "inputs", "job_id": JOB, "key": "a"})
    serve.take(lane, spawn=lambda fn, args: later.append((fn, args)), **_kw(seat))
    _marker(lane, {"op": "inputs", "job_id": JOB, "key": "b"})
    serve.take(lane, spawn=_inline, **_kw(seat))
    assert _answer(lane, "b")["error"] == "finish_underway"
    fn, args = later[0]
    fn(*args)
    assert _answer(lane, "a")["ok"]


def test_an_unexpected_fault_is_never_an_acceptance(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    lane, seat = world
    monkeypatch.setattr(finish, "inputs", lambda *a, **k: 1 / 0)
    out = serve.answer(lane, {"op": "inputs", "job_id": JOB}, **_kw(seat))
    assert out == {"ok": False, "error": "finisher_error", "message": "ZeroDivisionError"}


def test_the_broker_and_the_daemon_name_the_same_files_and_keys() -> None:

    from workspace_broker import drafting_finish

    assert (drafting_finish.MARKER_PREFIX, drafting_finish.ANSWER_PREFIX) == (serve.MARKER_PREFIX, serve.ANSWER_PREFIX)
    assert drafting_finish.key_of(JOB, ROWS) == finish.key_of(JOB, ROWS)
    assert drafting_finish.key_of(JOB, ROWS, ASKS) == finish.key_of(JOB, ROWS, ASKS) != finish.key_of(JOB, ROWS)


def test_a_job_with_no_notes_file_is_refused(world: Any) -> None:
    """MUTATION: let ``_target`` return no notes and the changes would reach the attorney nowhere."""
    lane, seat = world
    (lane.job_dir(JOB) / "envelope.json").write_text(json.dumps(_envelope(notes=False)))
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == "no_notes_file" and seat.sent == []


def test_the_readers_refusal_goes_back_to_the_agent(world: Any) -> None:
    """MUTATION: drop the reader call in ``finish.finish`` and a partly done ask files."""
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    no = json.dumps(
        {
            "asks": [{"i": 1, "met": False, "why": "only half"}, {"i": 2, "met": True, "why": "ok"}],
            "residue_instruction": False,
            "residue_why": "",
        }
    )
    got = _fin(lane, seat, ask_factory=reader(no))
    assert got["accepted"] is False and [r["code"] for r in got["reasons"]] == ["reader_not_met"]
    assert seat.sent == [] and lane.broker.records == []


@pytest.mark.parametrize("answer", ["not json at all", json.dumps({"asks": []})])
def test_a_reader_that_does_not_read_holds(world: Any, answer: str) -> None:
    """MUTATION: hand ``reader_unread`` back as a refusal and the agent gets a round to talk past it."""
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    with pytest.raises(finish.Stop) as exc:
        _fin(lane, seat, ask_factory=reader(answer))
    assert exc.value.error == "reader_failed" and seat.sent == [] and lane.broker.records == []


def test_a_reader_that_raises_holds(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))

    def broken(_d: Any, _j: str) -> Any:
        raise OSError("no firm config")

    with pytest.raises(finish.Stop) as exc:
        _fin(lane, seat, ask_factory=broken)
    assert exc.value.error == "reader_failed" and seat.sent == []


def test_the_reading_is_the_revise_lanes_one_call_for_the_whole_email(world: Any) -> None:
    """The asks are the revise lane's reading of the email (``instructions.read``,
    its stage and prompt), one call whatever the email's length."""
    from jobs.drafting.revise import instructions as ins

    lane, seat = world
    seen: list[str] = []
    request = "In No. 2 fix it.\nIn No. 3 fix it.\nIn No. 4 fix it.\nThanks."
    _request(lane, request)
    got = finish.inputs(lane, JOB, **{**_kw(seat), "read_factory": reading(calls=seen)})
    assert seen == [ins.STAGE]
    assert [a["numbers"] for a in got["asks"]] == [["2"], ["3"], ["4"]]


# ---- the asks code fixes at pull time (asks.read: the revise lane's reading) ----------------
def _request(lane: Lane, request: str) -> None:
    env = {**_envelope(), "request_text": request}
    (lane.job_dir(JOB) / "envelope.json").write_text(json.dumps(env), encoding="utf-8")


def _held_at_pull(lane: Lane, seat: Seat, error: str, **kw: Any) -> None:
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **{**_kw(seat), **kw})
    assert exc.value.error == error, exc.value.message
    kept = lane.job_dir(JOB) / "finisher" / "inputs.json"
    assert not kept.exists(), "nothing is handed out: no session starts"


def test_a_change_to_no_responses_words_is_held_at_the_pull(world: Any) -> None:
    """Example 1: only No. 3 would be done and the verification date left as
    it was. The lane leaves it (``no_standard_change``) and its checks refuse
    any change outside the responses. MUTATION: hand ``CANNOT`` items out as
    asks and the agent is paid for a revision no check can pass."""
    lane, seat = world
    line = "Fix the date in No. 3. Also correct the verification date to December 1."
    _request(lane, line)
    two = [
        item("Fix the date in No. 3.", ["3"]),
        item("Also correct the verification date to December 1.", [], "other", "whole"),
    ]
    _held_at_pull(lane, seat, "ask_outside_responses", read_factory=reading(two))


def test_a_change_naming_no_response_is_held_at_the_pull(world: Any) -> None:
    """The lane leaves it (``no_response_named``); no response may change for it
    (``lane.py``: ``response_unasked``)."""
    lane, seat = world
    line = "Fix the date in No. 3. Also fix the spelling of the doctor's name."
    _request(lane, line)
    two = [item("Fix the date in No. 3.", ["3"]), item("Also fix the spelling of the doctor's name.", [])]
    _held_at_pull(lane, seat, "ask_names_no_response", read_factory=reading(two))


@pytest.mark.parametrize(
    "line,quotes",
    [  # the two false-hold classes of the 2026-12-04 replay, read as the lane reads them
        ("In No. 4 add the dates, the providers and the amounts.", [["4"]]),
        ("In No. 3 the visit was not in March; change it to April.", [["3"]]),
        ("Fix No. 3 so it does not say she was treated twice.", [["3"]]),
        ("In Nos. 4 and 7 add the Bates range HART000120-000188.", [["4", "7"]]),
    ],
)
def test_an_and_in_a_list_or_a_not_that_names_the_defect_is_handed_out(
    world: Any, line: str, quotes: list[list[str]]
) -> None:
    """MUTATION: put back a finisher reader of its own (an "and" cut, a "not"
    keep check) and these lines are held, as 5 of 20 past requests were."""
    lane, seat = world
    _request(lane, line)
    got = finish.inputs(lane, JOB, **{**_kw(seat), "read_factory": reading()})
    assert [a["numbers"] for a in got["asks"]] == quotes


def test_a_change_the_lane_leaves_for_the_finisher_is_handed_out(world: Any) -> None:
    """A change the lane's writers cannot make inside a response (``Left``,
    a fact for several responses) is what the finisher is for: one ask on its
    numbers, every one of which must change (``ask_partly_done``)."""
    from jobs.drafting.revise import instructions as ins

    got = ins.Read({}, (), (ins.Left("In Nos. 2 and 3 add the second visit.", ("2", "3"), "fact_spans_responses"),))
    request = "In Nos. 2 and 3 add the second visit."
    assert [a.as_dict() for a in asks.from_read(got, request)] == [
        {"i": 1, "quote": request, "line": 1, "numbers": ["2", "3"]}
    ]


def test_the_lanes_saved_reading_is_used_with_no_call(world: Any) -> None:
    """The job's own ``data/instructions.json`` (``book_run.INSTRUCTIONS``) is
    the reading: no call. MUTATION: read again whatever was saved and the
    finisher pays for, and may differ from, what the lane read."""
    from jobs.drafting.revise import instructions as ins

    lane, seat = world
    saved = ins.Read({"00": (ins.Instruction("email", ASKS[0]["quote"], ("2",), "special_interrogatories",
                                             "rewrite_answer", (), ()),
                             ins.Instruction("email", ASKS[1]["quote"], ("3",), "special_interrogatories",
                                             "remove_sentence", (), ()))})  # fmt: skip
    data = lane.job_dir(JOB) / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / asks.SAVED).write_text(json.dumps(saved.to_dict()), encoding="utf-8")
    seen: list[str] = []
    got = finish.inputs(lane, JOB, **{**_kw(seat), "read_factory": reading(calls=seen)})
    assert seen == [] and [{k: a[k] for k in ("i", "quote", "numbers")} for a in got["asks"]] == [
        {k: a[k] for k in ("i", "quote", "numbers")} for a in ASKS
    ]


def test_the_lanes_refused_reading_is_checked_again_at_no_cost(world: Any) -> None:
    """The refused reading the lane kept (``instructions.refused.json``) is
    checked again by the lane's own check: a reading of every change it could
    not write is handed out; one it refused for a problem holds ``ask_unread``."""
    lane, seat = world
    data = lane.job_dir(JOB) / "data"
    data.mkdir(parents=True, exist_ok=True)
    docs = [{"key": "00", "set_type": "special_interrogatories", "numbers": [str(n) for n in range(1, 10)]}]
    good = {"items": [item(ASKS[0]["quote"], ["2"]), item(ASKS[1]["quote"], ["3"], "remove")]}
    body = {"email": REQUEST, "docs": docs, "problems": ["x"], "answers": [json.dumps(good)]}
    (data / asks.REFUSED).write_text(json.dumps(body), encoding="utf-8")
    seen: list[str] = []
    got = finish.inputs(lane, JOB, **{**_kw(seat), "read_factory": reading(calls=seen)})
    assert seen == [] and [a["numbers"] for a in got["asks"]] == [["2"], ["3"]]
    (lane.job_dir(JOB) / "finisher" / "inputs.json").unlink()
    bad = {"items": [item(ASKS[0]["quote"], ["2"])]}  # No. 3 in words no change kept
    (data / asks.REFUSED).write_text(json.dumps({**body, "answers": [json.dumps(bad)]}), encoding="utf-8")
    _held_at_pull(lane, seat, "ask_unread", read_factory=reading(calls=seen))
    assert seen == []


def test_a_reading_that_cannot_be_made_holds_unread(world: Any) -> None:
    """A pull never fails without a code: the factory's own failure holds."""
    lane, seat = world

    def unreachable(_d: Any, _j: str) -> Any:
        raise KeyError("models")

    _held_at_pull(lane, seat, "ask_unread", read_factory=unreachable)


def test_a_response_number_no_change_holds_is_held_unread(world: Any) -> None:
    """Example 5: the reading leaves out "Redo No. 9." The lane's own check
    refuses it (``instructions.uncovered``), twice, and it holds."""
    lane, seat = world
    line = "Update No. 2. Redo No. 9."
    _request(lane, line)
    _held_at_pull(lane, seat, "ask_unread", read_factory=reading([item("Update No. 2.", ["2"])]))


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        json.dumps({"items": "No. 2"}),
        json.dumps({"items": [item("change routine to brief", [])]}),
        json.dumps({"items": [item("In No. 2, please change routine to brief.", ["2"], "swap")]}),
    ],
)
def test_a_reading_code_cannot_take_is_held_unread(world: Any, answer: str) -> None:
    """Unparseable, the wrong shape, a number the quote does not hold, a mode
    not in its set: the lane's own check refuses it, and it holds."""
    lane, seat = world
    _held_at_pull(lane, seat, "ask_unread", read_factory=lambda _d, _j: asks.Reading(None, lambda *_a: answer))


def test_a_reading_that_fails_or_reads_no_change_is_held_unread(world: Any) -> None:
    lane, seat = world

    def boom(*_a: Any) -> str:
        raise OSError("the model is away")

    _held_at_pull(lane, seat, "ask_unread", read_factory=lambda _d, _j: asks.Reading(None, boom))
    _request(lane, "Thanks for the draft.")
    _held_at_pull(lane, seat, "ask_unread", read_factory=reading([]))


def test_a_preflight_hold_ends_the_pull_before_the_reading_is_paid(world: Any) -> None:
    from jobs.drafting.finisher import lane as lane_mod

    lane, seat = world
    seen: list[str] = []

    def held(*_a: Any) -> None:
        raise lane_mod.Held("rule_uncoded", "a rule with no code")

    _held_at_pull(lane, seat, "rule_uncoded", preflight_fn=held, read_factory=reading(calls=seen))
    assert seen == []


def test_the_frozen_asks_are_reused_and_a_later_email_is_read_again(world: Any) -> None:
    """MUTATION: reuse the frozen asks whatever the email says, and a later
    email's ask in the same thread reaches no check."""
    lane, seat = world
    seen: list[str] = []
    kw = {**_kw(seat), "read_factory": reading(calls=seen)}
    finish.inputs(lane, JOB, **kw)
    finish.inputs(lane, JOB, **kw)
    assert len(seen) == 1  # read once: the second pull reused the frozen list
    later = REQUEST + "\nAdded by pat@example.test in the same email thread:\nIn No. 4 add the Bates range."
    _request(lane, later)
    with pytest.raises(finish.Stop) as exc:  # the rows were written against the old asks
        _fin(lane, seat)
    assert exc.value.error == "inputs_first"
    got = finish.inputs(lane, JOB, **kw)
    assert len(seen) == 2 and [a["numbers"] for a in got["asks"]] == [["2"], ["3"], ["4"]]


def test_the_reading_is_paid_on_the_audit_model_and_the_jobs_own_ledger(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no fake, the reading is ``reading_for``: the firm's audit model (as
    ``book_run.values`` reads the email) through the paid doorway, on the
    job's usage ledger."""
    lane, seat = world
    used: list[str] = []
    monkeypatch.setattr(finish, "_firm", lambda _d: SimpleNamespace(data={}))
    monkeypatch.setattr(finish, "audit_ask", lambda d, j: (used.append(j), reading()(d, j).ask)[1])
    kw = {k: v for k, v in _kw(seat).items() if k != "read_factory"}
    finish.inputs(lane, JOB, **kw)
    assert used == [JOB]
