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
import re
from pathlib import Path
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


def preflight_passes(*_a: Any) -> None:
    """The lane's preflight stood in for, as ``lane_passes`` is."""
    return None


def _lines(user: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r"^\[\d+\] (.*)$", user, re.M)]


def classify(spans: dict[str, list[dict[str, Any]]] | None = None, calls: list[list[str]] | None = None) -> Any:
    """The classifier's model, faked: one call for the whole email; each line
    is one ask, the whole line, unless ``spans`` gives that line's asks.
    ``calls`` gets each call's lines."""

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        lines = _lines(user)
        if calls is not None:
            calls.append(lines)
        out = []
        for n, line in enumerate(lines, start=1):
            got = (spans or {}).get(line)
            got = got if got is not None else [{"span": line, "numbers_named": [], "keep": False}]
            out += [{"line": n, **x} for x in got]
        return json.dumps({"asks": out})

    return lambda _d, _j: ask


def _kw(seat: Seat) -> dict[str, Any]:
    return {
        "seat_factory": lambda: seat,
        "firm_name": lambda: "Example Firm",
        "ask_factory": reader(),
        "classify_factory": classify(),
        "preflight_fn": preflight_passes,
        "lane_check_fn": lane_passes,
    }


#: The asks code fixes from REQUEST (the whole of each line, as ``classify`` answers).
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


def test_the_classifier_reads_each_own_line() -> None:

    seen: list[list[str]] = []
    raw = asks.classify(REQUEST, classify(calls=seen)(None, JOB))
    assert seen == [asks.own_lines(REQUEST)] == [[ASKS[0]["quote"], ASKS[1]["quote"]]]
    assert [a.as_dict() for a in asks.verified(raw, asks.own_lines(REQUEST))] == ASKS


# ---- the asks code fixes at pull time (asks.classify, asks.verified) -------------------------
def _request(lane: Lane, request: str) -> None:
    env = {**_envelope(), "request_text": request}
    (lane.job_dir(JOB) / "envelope.json").write_text(json.dumps(env), encoding="utf-8")


def _held_at_pull(lane: Lane, seat: Seat, error: str, **kw: Any) -> None:
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **{**_kw(seat), **kw})
    assert exc.value.error == error, exc.value.message
    kept = lane.job_dir(JOB) / "finisher" / "inputs.json"
    assert not kept.exists(), "nothing is handed out: no session starts"


def test_an_ask_on_the_verification_is_held_at_the_pull(world: Any) -> None:
    """Example 1: only No. 3 would be done and the verification date left as
    it was. MUTATION: drop the outside-the-responses hold in ``asks._simple`` and the
    agent is paid to file a partial revision."""
    lane, seat = world
    _request(lane, "Fix the date in No. 3. Also correct the verification date to December 1.")
    line = "Fix the date in No. 3. Also correct the verification date to December 1."
    two = [
        {"span": "Fix the date in No. 3.", "numbers_named": ["3"], "keep": False},
        {"span": "Also correct the verification date to December 1.", "numbers_named": [], "keep": False},
    ]
    _held_at_pull(lane, seat, "ask_outside_responses", classify_factory=classify({line: two}))


@pytest.mark.parametrize(
    "line,code",
    [
        ("Fix the date in No. 3 and correct the verification date to December 1.", "ask_outside_responses"),
        ("In No. 3 change the date to Dec 1 and the amount to $500.", "ask_names_no_response"),
    ],
)
def test_a_span_that_is_not_one_simple_ask_is_held_at_the_pull(world: Any, line: str, code: str) -> None:
    """One span reading {3} must not let a revision changing No. 3's date alone
    pass for the whole ask. MUTATION: drop the per-clause check in
    ``asks.verified`` and both are handed out as one ask on No. 3."""
    lane, seat = world
    _request(lane, line)
    one = [{"span": line, "numbers_named": ["3"], "keep": False}]
    _held_at_pull(lane, seat, code, classify_factory=classify({line: one}))


def _verified(line: str) -> list[list[str]] | str:
    try:
        return [
            list(a.numbers)
            for a in asks.verified([{"line": 1, "span": line, "numbers_named": [], "keep": False}], [line])
        ]
    except asks.Hold as h:
        return h.code


@pytest.mark.parametrize(
    "line,code",
    [  # the re-read's probes, every one held
        ("Update No. 3 as well as the caption.", "ask_outside_responses"),
        ("Fix No. 3 plus the verification date.", "ask_outside_responses"),
        ("Fix No. 3 & the verification date.", "ask_outside_responses"),
        ("Fix No. 3 + the caption.", "ask_outside_responses"),
        ("Fix No. 3 then update the caption.", "ask_outside_responses"),
        ("Fix No. 3 along with the verification date.", "ask_outside_responses"),
        ("Fix No. 3, the verification date too.", "ask_outside_responses"),
        ("Fix No. 3\u2014and the verification date.", "ask_outside_responses"),
        ("Fix No. 3 and No. 4's verification.", "ask_outside_responses"),
        ("Fix No. 3 and correct the date in No. 3's verification.", "ask_outside_responses"),
        ("Revise No. 3 to match No. 4.", "ask_reference"),
        ("Make No. 3 the same as our answer to No. 5.", "ask_reference"),
        ("In No. 3, delete the reference to No. 2.", "ask_reference"),
    ],
)
def test_the_rereads_probes_are_held(line: str, code: str) -> None:
    assert _verified(line) == code


@pytest.mark.parametrize(
    "line,code",
    [  # one check each: MUTATION, drop that check in ``asks._simple`` and its line passes
        ("Leave No. 4 as is.", "ask_keep"),
        ("Revise No. 3 to match No. 4.", "ask_reference"),
        ("Fix the caption of No. 3.", "ask_outside_responses"),
        ("Fix No. 3 plus the amount.", "ask_compound"),
        ("Fix No. 3\u2014and the amount.", "ask_compound"),
        ("Fix No. 3; also fix No. 4.", "ask_compound"),
        ("Fix the date in No. 3 with the name in No. 4.", "ask_compound"),
        ("Fix No. 3, correct the date.", "ask_compound"),
        ("Fix the date.", "ask_names_no_response"),
    ],
)
def test_each_check_holds_on_its_own(line: str, code: str) -> None:
    assert _verified(line) == code


@pytest.mark.parametrize(
    "line",
    [  # the second review's keep probes. MUTATION: drop the quote straightening or a word of ``_KEEP``
        "Don\u2019t change No. 4.",
        "Please don\u2019t revise No. 4.",
        "Do not alter No. 4.",
        "No need to touch No. 4.",
        "No. 4 is fine as written.",
    ],
)
def test_a_leave_it_alone_in_any_words_holds_keep(line: str) -> None:
    assert _verified(line) == "ask_keep"


@pytest.mark.parametrize(
    "line,code",
    [  # the reader only holds: these common shapes go to SMD by hand (docstring)
        ("Change No. 3 to say she saw Dr. Lee 3 times.", "ask_names_no_response"),
        ('Change No. 6 to say "the lease began and ended in March".', "ask_names_no_response"),
        ('Change No. 6 to say "Plaintiff will update this response."', "ask_compound"),
        ('Change No. 6 to say "see attached".', "ask_reference"),
        ("Change No. 3 to reference Bates 0001-0045.", "ask_reference"),
        # the third review's leak cases: a stray quote, a period after an abbreviation
        (
            'Change No. 3 to say "she was injured. Also fix the caption and No. 5 to say "Smith"',
            "ask_outside_responses",
        ),
        ('Change No. 3 to say "she was hurt. Fix the date in No. 5 too. Thanks', "ask_compound"),
        ("Change No. 3 to say \u201cx.\u201d Fix the caption too.", "ask_outside_responses"),
        ('Change No. 3 to say "a "b" c" and fix the caption.', "ask_outside_responses"),
        ("Update No. 3 to name Acme Inc. The amount should be $500.", "ask_names_no_response"),
        ("Update No. 3 to name Acme Co. Same for the date.", "ask_names_no_response"),
        ("Change No. 3 to say Smith v. Jones. The verification date is wrong.", "ask_names_no_response"),
        ('Change No. 6 to say "x" and fix the caption.', "ask_outside_responses"),
    ],
)
def test_quotes_and_abbreviations_hold(line: str, code: str) -> None:
    """MUTATION: blank quoted text, or skip a sentence cut after an abbreviation,
    and a line here passes."""
    assert _verified(line) == code


@pytest.mark.parametrize(
    "line,want",
    [  # comma-only two-part shapes: code reads one ask, the reader's ``met`` judges the parts (docstring)
        ("Fix No. 3: date should be Dec 1, amount $500.", [["3"]]),
        ("Fix No. 3 so the date is right, the amount is right.", [["3"]]),
        ("Fix both dates in No. 3.", [["3"]]),
        ("No. 3 needs the date fixed, the amount corrected.", "ask_compound"),  # two verbs: held
        ("Fix No. 3, not just the date but the amount.", "ask_keep"),  # "not": held
    ],
)
def test_comma_only_two_part_asks_reach_the_reader_or_hold(line: str, want: Any) -> None:
    assert _verified(line) == want


@pytest.mark.parametrize(
    "line,numbers",
    [
        ("In Nos. 4 and 7 add the Bates range HART000120-000188.", ["4", "7"]),
        ("Change No. 6 to say the lease began March 2.", ["6"]),
        ("No. 3: fix the date.", ["3"]),
        ("In Nos. 4-7 add the date.", ["4", "5", "6", "7"]),
        ("In No. 3, fix the date. In No. 5, fix the name.", ["3", "5"]),
    ],
)
def test_one_simple_ask_per_clause_passes(line: str, numbers: list[str]) -> None:
    """ "and" inside a number mention is not a cut, and a verb after "to" is the first verb's object."""
    assert _verified(line) == [numbers]


def test_a_keep_phrase_holds_whatever_the_model_said(world: Any) -> None:
    """MUTATION: trust the model's keep in ``asks.verified`` and "Leave No. 4 as
    is." reaches the agent as a change to No. 4."""
    lane, seat = world
    line = "Leave No. 4 as is."
    _request(lane, line)
    lie = [{"span": line, "numbers_named": ["4"], "keep": False}]
    _held_at_pull(lane, seat, "ask_keep", classify_factory=classify({line: lie}))


def test_the_classifier_is_one_call_for_the_whole_email() -> None:
    """One paid call per pull whatever the email's length (send-path review)."""
    seen: list[list[str]] = []
    request = "In No. 2 fix it.\nIn No. 3 fix it.\nIn No. 4 fix it.\nThanks."
    asks.classify(request, classify(calls=seen)(None, JOB))
    assert len(seen) == 1 and len(seen[0]) == 4


def test_a_number_is_read_at_the_place_the_span_was_placed() -> None:
    """The span's numbers come from the one place ``_places`` found it, never
    from the first place its words occur elsewhere (send-path review)."""
    own = ["In No. 3 add it.", "Then, in No. 3 add it and No. 4."]
    text = "\n".join(own)
    a, b = asks._range(own, 6, "in No. 3 add it and No. 4")
    assert text[a:b] == "in No. 3 add it and No. 4"
    assert asks._numbers(a, b, revise_numbers.mentions(text)) == ("3", "4")


def test_a_classifier_that_cannot_be_reached_holds_unread(world: Any) -> None:
    """A pull never fails without a code: the factory's own failure holds."""
    lane, seat = world

    def unreachable(_d: Any, _j: str) -> Any:
        raise KeyError("models")

    _held_at_pull(lane, seat, "ask_unread", classify_factory=unreachable)


def test_an_ask_to_leave_a_response_as_it_is_is_held_at_the_pull(world: Any) -> None:
    """Example 4. MUTATION: drop the keep hold and "Leave No. 5" reaches the agent as a change to No. 5."""
    lane, seat = world
    line = "Update No. 2. Leave No. 5 as it is."
    _request(lane, line)
    two = [
        {"span": "Update No. 2.", "numbers_named": ["2"], "keep": False},
        {"span": "Leave No. 5 as it is.", "numbers_named": ["5"], "keep": True},
    ]
    _held_at_pull(lane, seat, "ask_keep", classify_factory=classify({line: two}))


def test_a_response_number_no_ask_holds_is_held_unread(world: Any) -> None:
    """Example 5: the classifier leaves out "Redo No. 9." MUTATION: drop the
    ``instructions.uncovered`` hold and No. 9 is never asked of the agent."""
    lane, seat = world
    line = "Update No. 2. Redo No. 9."
    _request(lane, line)
    one = [{"span": "Update No. 2.", "numbers_named": ["2"], "keep": False}]
    _held_at_pull(lane, seat, "ask_unread", classify_factory=classify({line: one}))


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        json.dumps({"asks": "No. 2"}),
        json.dumps({"asks": [{"span": "change routine to brief", "numbers_named": [], "keep": False}]}),
        json.dumps({"asks": [{"span": "In No. 2, change routine", "numbers_named": [], "keep": "no"}]}),
        json.dumps({"asks": [{"span": "In No. 2", "numbers_named": [], "keep": False, "why": "x"}]}),
    ],
)
def test_a_classifier_answer_code_cannot_take_is_held_unread(world: Any, answer: str) -> None:
    """Unparseable, the wrong shape, a span not verbatim in its line, a keep
    that is not true or false, a key it does not know: held, never an empty list."""
    lane, seat = world
    _held_at_pull(lane, seat, "ask_unread", classify_factory=lambda _d, _j: lambda *_a: answer)


def test_a_classifier_that_fails_or_reads_no_asks_is_held_unread(world: Any) -> None:
    lane, seat = world

    def boom(*_a: Any) -> str:
        raise OSError("the model is away")

    _held_at_pull(lane, seat, "ask_unread", classify_factory=lambda _d, _j: boom)
    _held_at_pull(lane, seat, "ask_unread", classify_factory=lambda _d, _j: lambda *_a: json.dumps({"asks": []}))


def test_a_span_placed_twice_in_the_email_is_held_unread(world: Any) -> None:
    lane, seat = world
    _request(lane, "In No. 2 add the date.\nIn No. 2 add the date.")
    _held_at_pull(lane, seat, "ask_unread")


def test_a_preflight_hold_ends_the_pull_before_the_classifier_is_paid(world: Any) -> None:
    from jobs.drafting.finisher import lane as lane_mod

    lane, seat = world
    seen: list[list[str]] = []

    def held(*_a: Any) -> None:
        raise lane_mod.Held("rule_uncoded", "a rule with no code")

    _held_at_pull(lane, seat, "rule_uncoded", preflight_fn=held, classify_factory=classify(calls=seen))
    assert seen == []


def test_the_frozen_asks_are_reused_and_a_later_email_is_read_again(world: Any) -> None:
    """MUTATION: reuse the frozen asks whatever the email says, and a later
    email's ask in the same thread reaches no check."""
    lane, seat = world
    seen: list[list[str]] = []
    kw = {**_kw(seat), "classify_factory": classify(calls=seen)}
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


def test_the_classifier_is_paid_on_the_jobs_own_ledger(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no fake, the classifier is ``reader_ask``: the firm's review model
    through the paid doorway, recorded on the job's usage ledger."""
    lane, seat = world
    used: list[str] = []
    monkeypatch.setattr(finish, "reader_ask", lambda d, j: (used.append(j), classify()(d, j))[1])
    kw = {k: v for k, v in _kw(seat).items() if k != "classify_factory"}
    finish.inputs(lane, JOB, **kw)
    assert used == [JOB]
