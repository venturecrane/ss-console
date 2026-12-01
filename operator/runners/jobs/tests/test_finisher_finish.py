"""The finisher's daemon half (drafting/finisher/finish.py, handback.py, serve.py):
the inputs it hands the agent, and accepted rows handed back to the revise lane
as its own edit artifact with its resume marker; the finisher files nothing and
sends nothing, and every refusal writes nothing.

Lifecycle cells (the drafting lane's lifecycle evidence is these fakes and the
host-matrix goldens; ``lifecycle_matrix.py`` is the chronology's):

* failed + accepted rows -> handed back: revise-edit written, resume marker, no record
* held   + accepted rows -> failed, handed back (the lane resumes a failed job)
* any    + refused rows / base moved / reader refused -> nothing written

The lane's own run of a handed-back job (render, notes, filing, reply) is
``test_finisher_hands_back.py``.

Every name, matter, date and figure is invented; no test makes a network call.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest

from bin.lib import work_health_drafting as triage
from jobs.drafting import endings
from drafting_testkit import make_inputs
from jobs.drafting.finisher import finish, handback, serve

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
FOLDER = "folder-1"
REQUEST = "Please change routine to brief in the second paragraph.\nAlso remove the reservation sentence."
JOB = "01JOBFINISHER0000000000000"
PRIOR = "01JOBPRIOR00000000000000000"
DRAFT_NAME = "Example Responses.docx"
NOTES_NAME = "Example Notes.docx"


def _docx(paras: list[str]) -> bytes:
    d = docx.Document()
    d.add_heading(paras[0], 1)  # the lane's checklist targets a headed section
    for t in paras[1:]:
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
#: The revise lane's checklist for REQUEST, as its checklist stage leaves it.
CHECKLIST = {
    "items": [
        {
            "id": "c1",
            "quote": "Please change routine to brief in the second paragraph.",
            "kind": "replace_text",
            "target": "Example Responses",
            "params": {"old": "routine", "new": "brief"},
        },
        {"id": "c2", "quote": "Also remove the reservation sentence.", "kind": "other", "target": "Example Responses"},
    ]
}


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
    lane.inputs_dir = str(make_inputs(tmp_path / "inputs"))  # the firm file: the base proof reads its format
    jd = lane.job_dir(JOB)
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps(_envelope()), encoding="utf-8")
    data = lane.job_dir(PRIOR) / "data"
    (data / "text").mkdir(parents=True)
    (data / "text" / "ex1.txt").write_text("Exampletown Clinic billed $412.50 for the visit.", encoding="utf-8")
    row1 = {"name": "EX-1 Example Ledger.pdf", "text_path": str(data / "text" / "ex1.txt")}
    (data / "extracted.jsonl").write_text(json.dumps(row1) + "\n", encoding="utf-8")
    own = lane.job_dir(JOB) / "data"
    own.mkdir()
    done = {"status": "done"}
    (own / "state.json").write_text(json.dumps({"destination": done, "revise-base": done, "revise-checklist": done}))
    (own / "checklist.json").write_text(json.dumps(CHECKLIST), encoding="utf-8")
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


def _kw(seat: Seat) -> dict[str, Any]:
    return {"seat_factory": lambda: seat, "firm_name": lambda: "Example Firm", "ask_factory": reader()}


ASKS = [
    {"i": 1, "quote": "Please change routine to brief in the second paragraph."},
    {"i": 2, "quote": "Also remove the reservation sentence."},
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


def _fin(lane: Lane, seat: Seat, rows: Any = None, asks: Any = None, **kw: Any) -> dict[str, Any]:
    return finish.finish(
        lane, JOB, ROWS if rows is None else rows, asks=ASKS if asks is None else asks, **{**_kw(seat), **kw}
    )


# ---- inputs --------------------------------------------------------------------------------
def test_inputs_hand_the_agent_everything_it_reads(world: Any) -> None:
    lane, seat = world
    got = finish.inputs(lane, JOB, **_kw(seat))
    assert got["ok"] and got["kind"] == "revise_discovery_response" and got["request_text"] == REQUEST
    assert [a["i"] for a in got["asks"]] == [1, 2]
    assert got["blocks"][1] == {"n": 2, "text": "The responding party states that the visit was routine."}
    assert got["sources"] == [
        {"file": "EX-1 Example Ledger.pdf", "text": "Exampletown Clinic billed $412.50 for the visit."}
    ]
    import base64

    assert base64.b64decode(got["base"]["docx_b64"]) == BASE and got["base"]["name"] == DRAFT_NAME
    kept = json.loads((lane.job_dir(JOB) / "finisher" / "inputs.json").read_text())
    assert kept["sha256"] == hashlib.sha256(BASE).hexdigest() and kept["versionId"] == "v1"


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
    assert classes == {"smd_resume", "smd_fix", "smd_hand", "smd_check", "smd_request"}
    assert not finish.eligible_code("revise_unchanged") and not finish.eligible_code("phrase_missing")
    assert not finish.eligible_code("handoff_mismatch")  # finished by hand, never handed back again
    assert not finish.eligible_code("handoff_unchecked")


# ---- finish --------------------------------------------------------------------------------
def _marker_path(lane: Lane) -> Path:
    return lane.queue / f".resume-{JOB}.json"


def _data(lane: Lane) -> Path:
    return lane.job_dir(JOB) / "data"


def test_accepted_rows_are_handed_back_to_the_lane(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat)
    assert got == {"ok": True, "accepted": True, "outcome": "handed_back", "job_id": JOB}, got
    # The finisher files nothing, records nothing and wakes nobody: the lane does all three.
    assert seat.sent == [] and lane.broker.records == [] and not lane.states[JOB]["wake"]["pending"]
    assert not [c for c in lane.broker.client.calls if c["action"] == "delivery_proof_record"]
    marker = json.loads(_marker_path(lane).read_text())
    assert marker["job_id"] == JOB and marker["redo"] == []
    revised = (_data(lane) / "revised.md").read_text()
    assert "visit was brief" in revised and "reserves every objection" not in revised
    rev = json.loads((_data(lane) / "revision.json").read_text())
    # Code decides the first; the second code cannot decide, so it stays to be read (never "made").
    assert [(s["status"], s["how"]) for s in rev["statuses"]] == [("met", "code"), ("read", "reading")]
    assert rev["by"] == "finisher"
    st = json.loads((_data(lane) / "state.json").read_text())
    assert st["revise-edit"]["by"] == "finisher" and st["revise-edit"]["form_set"] is False
    assert all(st[s]["status"] == "done" for s in handback.HANDED)
    # The base pinned to the file read at inputs: the lane renders and compares against it.
    pin = json.loads((_data(lane) / "base" / "base.json").read_text())
    assert pin["filed"]["draft"] == hashlib.sha256(BASE).hexdigest() and pin["versions"]["draft"] == "v1"
    assert (_data(lane) / "base" / "draft.docx").read_bytes() == BASE


def test_a_held_job_moves_to_failed_and_is_handed_back(world: Any) -> None:
    lane, seat = world
    lane.broker.row.update(state="held", reason="request_incomplete: no kind named")
    lane.states[JOB].update(state="held", wake={"pending": False, "task": "Outcome: held."})
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat)
    assert got["outcome"] == "handed_back", got
    assert [s for s, _f in lane.broker.records] == ["failed"]  # the lane resumes a failed job
    assert lane.broker.records[0][1]["reason"] == "request_incomplete: no kind named"
    assert _marker_path(lane).is_file() and seat.sent == []


def test_an_item_the_lanes_own_checks_find_not_made_is_refused(world: Any) -> None:
    """The gate reads the email; the lane's own checks read its checklist. A
    revision the lane would refuse is refused here, with nothing written.
    MUTATION: drop the ``not_made`` test in ``handback.apply`` and the lane
    is handed an edit its own checks refuse."""
    lane, seat = world
    items = json.loads(json.dumps(CHECKLIST))
    items["items"][0]["params"]["new"] = "short"
    (_data(lane) / "checklist.json").write_text(json.dumps(items))
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat)
    assert got["accepted"] is False and [r["code"] for r in got["reasons"]] == ["not_made"], got
    assert not _marker_path(lane).exists() and not (_data(lane) / "revised.md").exists()


@pytest.mark.parametrize("record", [{"draft": {"sent": True, "proven": False}}, "not json"])
def test_a_version_the_lane_may_have_sent_is_never_taken(world: Any, record: Any) -> None:
    """MUTATION: drop ``may_have_been_sent`` in ``finish._row``."""
    lane, seat = world
    body = record if isinstance(record, str) else json.dumps(record)
    (_data(lane) / "versions.json").write_text(body)
    for call in (lambda: finish.inputs(lane, JOB, **_kw(seat)), lambda: _fin(lane, seat)):
        with pytest.raises(finish.Stop) as exc:
            call()
        assert exc.value.error == "may_have_been_sent"
    assert not (lane.job_dir(JOB) / "finisher" / "inputs.json").exists() and not _marker_path(lane).exists()


def test_a_job_with_no_checklist_is_refused(world: Any) -> None:
    lane, seat = world
    (_data(lane) / "checklist.json").unlink()
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == "no_checklist" and not (lane.job_dir(JOB) / "finisher").exists()


def test_a_hand_back_cut_short_writes_its_marker_once(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The marker never landed: the same rows again write the marker only and
    answer as before, with no second paid read. MUTATION: drop the kept-record
    path in ``finish.finish`` and the reader is paid again and every file is
    written again."""
    lane, seat = world
    reads: list[str] = []

    def counted(_d: Any, _j: str) -> Any:
        def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
            reads.append(stage)
            return MET

        return ask

    finish.inputs(lane, JOB, **_kw(seat))
    real = handback._marker
    monkeypatch.setattr(handback, "_marker", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        _fin(lane, seat, ask_factory=counted)
    assert not _marker_path(lane).exists() and len(reads) == 1
    monkeypatch.setattr(handback, "_marker", real)
    state = (_data(lane) / "state.json").read_bytes()
    got = _fin(lane, seat, ask_factory=counted)
    assert got["outcome"] == "handed_back" and _marker_path(lane).is_file()
    assert (_data(lane) / "state.json").read_bytes() == state and len(reads) == 1  # nothing done twice


def test_a_declared_ask_is_handed_back_unchanged(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    rows = [ROWS[0], {"ask": 2, "none": "the reservation sentence is required by the firm's standard"}]
    items = {"items": CHECKLIST["items"][:1]}  # the lane's checklist named only the first ask
    (_data(lane) / "checklist.json").write_text(json.dumps(items))
    got = _fin(lane, seat, rows)
    assert got["outcome"] == "handed_back", got
    assert "reserves every objection" in (_data(lane) / "revised.md").read_text()


def test_refused_rows_file_nothing_and_send_nothing(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    got = _fin(lane, seat, ROWS[:1])
    assert got == {"ok": True, "accepted": False, "reasons": [got["reasons"][0]]}
    assert got["reasons"][0]["code"] == "ask_uncovered"
    assert seat.sent == [] and lane.broker.records == [] and not lane.states[JOB]["wake"]["pending"]
    assert not _marker_path(lane).exists()


def test_a_file_saved_after_inputs_is_base_changed(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))
    seat.save_by_hand("D1", _docx(["EXAMPLE RESPONSES", "Saved by hand since."]))
    got = _fin(lane, seat)
    assert not got["accepted"] and [r["code"] for r in got["reasons"]] == ["base_changed"]
    assert seat.sent == [] and lane.broker.records == [] and not _marker_path(lane).exists()


def test_finish_before_inputs_is_refused(world: Any) -> None:
    lane, seat = world
    with pytest.raises(finish.Stop) as exc:
        _fin(lane, seat)
    assert exc.value.error == "inputs_first"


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
    key = finish.key_of(JOB, ROWS, ASKS)
    _marker(lane, {"op": "finish", "job_id": JOB, "key": key, "edits": ROWS, "asks": ASKS})
    serve.take(lane, spawn=_inline, **_kw(seat))
    first = _answer(lane, key)
    assert first["outcome"] == "handed_back" and seat.sent == []
    state = (_data(lane) / "state.json").read_bytes()
    _marker(lane, {"op": "finish", "job_id": JOB, "key": key, "edits": ROWS, "asks": ASKS})
    serve.take(lane, spawn=_inline, **_kw(seat))
    assert _answer(lane, key) == first and (_data(lane) / "state.json").read_bytes() == state  # handed back once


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


def test_the_inputs_hand_the_emails_own_lines() -> None:
    from jobs.drafting.finisher import asks

    assert asks.listed_lines(REQUEST) == [{"i": 1, "text": ASKS[0]["quote"]}, {"i": 2, "text": ASKS[1]["quote"]}]
